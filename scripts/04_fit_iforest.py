"""Entraîne Isolation Forest sur les commandes éligibles d'apprentissage (méthode 2).

Isolation Forest construit des arbres qui coupent les données au hasard. Une
commande au profil rare est isolée en peu de coupes ; une commande ordinaire en
demande beaucoup. Le score est d'autant plus élevé que la commande est isolée vite.

Variables et transformations (point ouvert 5, décision du 2026-12-10) : valeur des
articles, fret, ratio de fret (logarithme log1p) et durée de livraison (brute).

Entrée  : work/orders_split.parquet (seules les lignes `apprentissage` sont lues)
Sorties : models/iforest.joblib (modèle), models/features.json (variables,
          transformations, réglages, sens du score)

Lancement :
    .\\env\\Scripts\\python.exe scripts\\04_fit_iforest.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.detectors import iforest_scores, load_iforest  # noqa: E402
from common.features import TRANSFORMS, add_delivery_features, model_matrix  # noqa: E402
from common.quality import STATUS_OK, assess_quality  # noqa: E402

LOGGER = logging.getLogger("fit_iforest")

TRAIN_PERIOD = "apprentissage"
SCORE_RULE = (
    "score_iforest = -score_samples(X) ; scikit-learn renvoie l'oppose du score d'anomalie "
    "de l'article d'origine (plus il est bas, plus c'est anormal) : l'oppose augmente donc avec "
    "le caractere inhabituel ; score vide si la commande n'est pas eligible"
)
# Quantile utilisé pour fabriquer une commande extrême dans le contrôle du sens du score
EXTREME_QUANTILE = 0.999


def load_training_orders(path):
    """Lit les commandes d'apprentissage et leur applique les règles de Silver.

    Entrée : chemin de work/orders_split.parquet.
    Sortie : DataFrame des commandes d'apprentissage avec variables calculées
    et statut de qualité (mêmes fonctions que le subscriber).
    """
    orders = pd.read_parquet(path)
    training = orders[orders["periode"] == TRAIN_PERIOD]
    return assess_quality(add_delivery_features(training))


def build_spec(settings, seed):
    """Décrit les variables, les transformations et les réglages du modèle.

    Entrée : section detection.iforest de la configuration, graine.
    Sortie : dictionnaire qui sera écrit dans models/features.json.
    Règle : une variable absente de `log1p_variables` est utilisée telle quelle.
    """
    variables = settings["variables"]
    unknown = [v for v in settings["log1p_variables"] if v not in variables]
    if unknown:
        raise ValueError(f"log1p_variables hors de variables : {unknown}")
    transformations = {v: ("log1p" if v in settings["log1p_variables"] else "aucune") for v in variables}
    return {
        "methode": "Isolation Forest (scikit-learn)",
        "version_scikit_learn": sklearn.__version__,
        "periode": TRAIN_PERIOD,
        "variables": variables,
        "transformations": transformations,
        "hyperparametres": {
            "n_estimators": settings["n_estimators"],
            "max_samples": settings["max_samples"],
            "contamination": "auto",
            "random_state": seed,
        },
        "sens_du_score": SCORE_RULE,
    }


def train(matrix, spec):
    """Entraîne une forêt avec les réglages de `spec`.

    Entrée : tableau des variables transformées, description du modèle.
    Sortie : modèle IsolationForest entraîné.
    Règle : `contamination` n'influence pas `score_samples` ; le seuil d'alerte
    est fixé à part, sur la validation (script 05).
    """
    params = spec["hyperparametres"]
    model = IsolationForest(
        n_estimators=params["n_estimators"],
        max_samples=params["max_samples"],
        contamination=params["contamination"],
        random_state=params["random_state"],
    )
    return model.fit(matrix)


def extreme_and_median_orders(eligible, spec):
    """Fabrique deux commandes de contrôle : une médiane et une extrême.

    Entrée : commandes éligibles d'apprentissage, description du modèle.
    Sortie : DataFrame de deux lignes (médiane, extrême) avec les variables brutes.
    Règle : l'extrême prend pour chaque variable le double de son quantile 99,9 %.
    """
    raw = eligible[spec["variables"]].astype("float64")
    median = raw.median()
    extreme = raw.quantile(EXTREME_QUANTILE) * 2
    probe = pd.DataFrame([median, extreme], index=["mediane", "extreme"])
    probe["quality_status"] = STATUS_OK
    return probe


def run_checks(training, eligible, matrix, scores, retrained_scores, reloaded_scores, probe_scores):
    """Contrôle les données d'entraînement et les scores obtenus.

    Entrée : commandes d'apprentissage, éligibles, tableau transformé, scores du
    modèle, d'un second entraînement, du modèle relu sur disque, des deux
    commandes de contrôle.
    Sortie : dictionnaire {nom du contrôle: True/False}.
    """
    return {
        "uniquement_apprentissage": bool((training["periode"] == TRAIN_PERIOD).all()),
        "uniquement_eligibles": bool((eligible["quality_status"] == STATUS_OK).all()),
        "variables_finies": bool(np.isfinite(matrix.to_numpy()).all()),
        "score_present_pour_chaque_eligible": bool(scores.notna().all()),
        "deux_entrainements_memes_scores": bool(np.array_equal(scores.to_numpy(), retrained_scores.to_numpy())),
        "modele_relu_memes_scores": bool(np.array_equal(scores.to_numpy(), reloaded_scores.to_numpy())),
        "score_plus_eleve_pour_commande_extreme": bool(probe_scores["extreme"] > probe_scores["mediane"]),
    }


def main():
    """Point d'entrée : lecture, entraînement, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    spec = build_spec(config["detection"]["iforest"], config["seed"])
    unknown_transforms = set(spec["transformations"].values()) - set(TRANSFORMS)
    if unknown_transforms:
        LOGGER.error("Transformations inconnues : %s", unknown_transforms)
        return 1

    input_path = config["resolved_paths"]["work"] / "orders_split.parquet"
    LOGGER.info("Lecture de %s (période %s uniquement)", input_path, TRAIN_PERIOD)
    training = load_training_orders(input_path)
    eligible = training[training["quality_status"] == STATUS_OK]
    LOGGER.info("Apprentissage : %d commandes, dont %d éligibles", len(training), len(eligible))
    LOGGER.info("Variables : %s", spec["transformations"])
    spec["effectif_apprentissage"] = int(len(eligible))

    matrix = model_matrix(eligible, spec)
    model = train(matrix, spec)
    scores = iforest_scores(eligible, model, spec)
    retrained_scores = iforest_scores(eligible, train(matrix, spec), spec)

    models_dir = config["resolved_paths"]["models"]
    models_dir.mkdir(parents=True, exist_ok=True)
    model_path = models_dir / "iforest.joblib"
    features_path = models_dir / "features.json"
    joblib.dump(model, model_path)
    features_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    reloaded_model, reloaded_spec = load_iforest(model_path, features_path)
    reloaded_scores = iforest_scores(eligible, reloaded_model, reloaded_spec)
    probe = extreme_and_median_orders(eligible, spec)
    probe_scores = iforest_scores(probe, model, spec)
    checks = run_checks(training, eligible, matrix, scores, retrained_scores, reloaded_scores, probe_scores)

    quantiles = scores.quantile([0.5, 0.9, 0.98, 0.99])
    LOGGER.info("Score sur l'apprentissage : minimum %.4f, médiane %.4f, 90e %.4f, 98e %.4f, 99e %.4f, maximum %.4f",
                scores.min(), *quantiles.tolist(), scores.max())
    LOGGER.info("Commande de contrôle : médiane %.4f, extrême %.4f", probe_scores["mediane"], probe_scores["extreme"])
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-40s %s", name, "OK" if passed else "ÉCHEC")

    spec["controles"] = checks
    features_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", model_path)
    LOGGER.info("Écrit : %s", features_path)

    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
