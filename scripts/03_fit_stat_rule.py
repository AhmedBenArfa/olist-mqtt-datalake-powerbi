"""Apprend la référence statistique par région (méthode 1 de détection).

Pour chaque région client et pour chacune des deux variables (durée de
livraison, ratio de fret), la règle retient la médiane et l'écart absolu médian
des commandes éligibles de la période d'apprentissage. Une région qui a moins de
`detection.min_region_count` commandes, ou dont la dispersion est nulle, utilise
la référence globale.

Entrée  : work/orders_split.parquet (seules les lignes `apprentissage` sont lues)
Sortie  : models/stat_rule.json

Lancement :
    .\\env\\Scripts\\python.exe scripts\\03_fit_stat_rule.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.detectors import MAD_SCALE, STAT_VARIABLES, median_and_mad, stat_deviations  # noqa: E402
from common.features import add_delivery_features  # noqa: E402
from common.quality import STATUS_OK, assess_quality  # noqa: E402

LOGGER = logging.getLogger("fit_stat_rule")

TRAIN_PERIOD = "apprentissage"
FORMULA = (
    "ecart = (valeur - mediane) / (1.4826 * ecart_absolu_median), pour delivery_days et "
    "freight_ratio, avec la reference de la region du client (reference globale si la region "
    "est en repli, absente ou inconnue) ; score_stat = max(ecart_delivery_days, "
    "ecart_freight_ratio, 0) ; score vide si la commande n'est pas eligible"
)
# Écart ajouté à la durée pour vérifier que le score augmente avec le caractère inhabituel
MONOTONY_SHIFT_DAYS = 10


def load_training_orders(path):
    """Lit les commandes d'apprentissage et leur applique les règles de Silver.

    Entrée : chemin de work/orders_split.parquet.
    Sortie : DataFrame des commandes d'apprentissage avec variables calculées
    et statut de qualité (mêmes fonctions que le subscriber).
    Règle : validation et test ne sont jamais lus pour construire la référence.
    """
    orders = pd.read_parquet(path)
    training = orders[orders["periode"] == TRAIN_PERIOD]
    return assess_quality(add_delivery_features(training))


def describe(values):
    """Résume une variable : médiane et écart absolu médian.

    Entrée : Series de réels.
    Sortie : dictionnaire {mediane, ecart_absolu_median}.
    """
    median, mad = median_and_mad(values)
    return {"mediane": median, "ecart_absolu_median": mad}


def fit_rule(eligible, min_region_count):
    """Construit la règle : référence globale, références régionales, replis.

    Entrée : commandes éligibles d'apprentissage, effectif minimal par région.
    Sortie : dictionnaire prêt à écrire en JSON.
    Règle : une région garde sa propre référence seulement si elle a au moins
    `min_region_count` commandes et une dispersion non nulle sur les deux
    variables ; sinon elle est listée en repli et utilise la référence globale.
    """
    global_reference = {variable: describe(eligible[variable]) for variable in STAT_VARIABLES}
    regional, fallback = {}, {}
    known = eligible[eligible["customer_state"].notna()]
    for state, group in known.groupby("customer_state", sort=True):
        count = len(group)
        if count < min_region_count:
            fallback[state] = {"effectif": count, "motif": f"effectif_insuffisant ({count} < {min_region_count})"}
            continue
        reference = {variable: describe(group[variable]) for variable in STAT_VARIABLES}
        null_spread = [v for v in STAT_VARIABLES if reference[v]["ecart_absolu_median"] == 0]
        if null_spread:
            fallback[state] = {"effectif": count, "motif": "dispersion_nulle:" + ",".join(null_spread)}
            continue
        regional[state] = {"effectif": count, **reference}

    return {
        "methode": "mediane et ecart absolu median par region client",
        "source": "work/orders_split.parquet",
        "periode": TRAIN_PERIOD,
        "variables": STAT_VARIABLES,
        "constante_ecart_absolu_median": MAD_SCALE,
        "min_region_count": min_region_count,
        "formule": FORMULA,
        "effectifs": {
            "commandes_apprentissage_eligibles": int(len(eligible)),
            "region_absente": int(eligible["customer_state"].isna().sum()),
            "regions_avec_reference_propre": len(regional),
            "regions_en_repli": len(fallback),
        },
        "reference_globale": {"effectif": int(len(eligible)), **global_reference},
        "references_regionales": regional,
        "regions_en_repli": fallback,
    }


def run_checks(training, eligible, rule, scores):
    """Contrôle la règle et les scores obtenus sur l'apprentissage.

    Entrée : commandes d'apprentissage, éligibles, règle, scores des éligibles.
    Sortie : dictionnaire {nom du contrôle: True/False}.
    """
    regional_counts = sum(ref["effectif"] for ref in rule["references_regionales"].values())
    fallback_counts = sum(ref["effectif"] for ref in rule["regions_en_repli"].values())
    all_spreads = [rule["reference_globale"][v]["ecart_absolu_median"] for v in STAT_VARIABLES] + [
        ref[v]["ecart_absolu_median"] for ref in rule["references_regionales"].values() for v in STAT_VARIABLES
    ]

    shifted = eligible.copy()
    shifted["delivery_days"] = shifted["delivery_days"] + MONOTONY_SHIFT_DAYS
    shifted_scores = stat_deviations(shifted, rule)["score_stat"]
    return {
        "uniquement_apprentissage": bool((training["periode"] == TRAIN_PERIOD).all()),
        "uniquement_eligibles": bool((eligible["quality_status"] == STATUS_OK).all()),
        "effectifs_coherents": regional_counts + fallback_counts + rule["effectifs"]["region_absente"]
        == len(eligible),
        "effectif_minimal_respecte": all(
            ref["effectif"] >= rule["min_region_count"] for ref in rule["references_regionales"].values()
        ),
        "dispersions_strictement_positives": all(spread > 0 for spread in all_spreads),
        "score_present_pour_chaque_eligible": bool(scores.notna().all()),
        "score_jamais_negatif": bool((scores >= 0).all()),
        "score_croissant_avec_la_duree": bool((shifted_scores >= scores).all() and (shifted_scores > scores).any()),
    }


def main():
    """Point d'entrée : lecture, apprentissage, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    min_region_count = config["detection"]["min_region_count"]
    if not isinstance(min_region_count, int) or min_region_count < 1:
        LOGGER.error("detection.min_region_count doit être un entier ≥ 1 (actuellement %s)", min_region_count)
        return 1

    input_path = config["resolved_paths"]["work"] / "orders_split.parquet"
    LOGGER.info("Lecture de %s (période %s uniquement)", input_path, TRAIN_PERIOD)
    training = load_training_orders(input_path)
    eligible = training[training["quality_status"] == STATUS_OK]
    LOGGER.info("Apprentissage : %d commandes, dont %d éligibles", len(training), len(eligible))

    rule = fit_rule(eligible, min_region_count)
    scores = stat_deviations(eligible, rule)["score_stat"]
    checks = run_checks(training, eligible, rule, scores)
    rule["controles"] = checks

    for variable in STAT_VARIABLES:
        ref = rule["reference_globale"][variable]
        LOGGER.info("Référence globale %-14s médiane %.4f  écart absolu médian %.4f",
                    variable, ref["mediane"], ref["ecart_absolu_median"])
    LOGGER.info("Régions avec référence propre : %d ; en repli : %d %s",
                len(rule["references_regionales"]), len(rule["regions_en_repli"]),
                {state: info["motif"] for state, info in rule["regions_en_repli"].items()})
    quantiles = scores.quantile([0.5, 0.9, 0.98, 0.99])
    LOGGER.info("Score sur l'apprentissage : médiane %.3f, 90e %.3f, 98e %.3f, 99e %.3f, maximum %.3f",
                *quantiles.tolist(), scores.max())
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-36s %s", name, "OK" if passed else "ÉCHEC")

    output_path = config["resolved_paths"]["models"] / "stat_rule.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(rule, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", output_path)

    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
