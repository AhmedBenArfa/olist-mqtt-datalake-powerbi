"""Chargement et application des méthodes de détection.

Ces fonctions sont les SEULES à calculer les scores. Elles servent hors ligne
(contrôles de l'entraînement, calibration des seuils) et en ligne (subscriber),
pour qu'une même commande reçoive toujours le même score.

Règle commune : seules les commandes éligibles (quality_status = ok) reçoivent
un score ; les autres gardent un score vide, jamais 0 (non évaluée ≠ normale).

Méthode statistique : pour chaque variable, écart robuste à la référence de la
région du client (médiane et écart absolu médian appris sur l'apprentissage).

Isolation Forest : profil conjoint de la valeur, du fret, du ratio de fret et de
la durée ; score = opposé de `score_samples` de scikit-learn.

Décision : une commande évaluée est signalée si son score est STRICTEMENT
supérieur au seuil figé de la méthode (models/thresholds.json).
"""

import hashlib
import json

import joblib
import numpy as np
import pandas as pd

from common.features import model_matrix
from common.quality import STATUS_OK

# Facteur qui rend l'écart absolu médian comparable à un écart-type
# lorsque les données suivent une loi normale.
MAD_SCALE = 1.4826

STAT_VARIABLES = ["delivery_days", "freight_ratio"]


def median_and_mad(values):
    """Calcule la médiane et l'écart absolu médian d'une variable.

    Entrée : Series de réels (les valeurs vides sont ignorées).
    Sortie : couple (médiane, écart absolu médian) en réels Python.
    Règle : écart absolu médian = médiane des |valeur − médiane| ; contrairement
    à l'écart-type, quelques valeurs extrêmes ne le font presque pas bouger.
    """
    clean = values.dropna()
    median = float(clean.median())
    mad = float((clean - median).abs().median())
    return median, mad


def load_stat_rule(path):
    """Lit le fichier models/stat_rule.json produit par 03_fit_stat_rule.py.

    Entrée : chemin du fichier.
    Sortie : dictionnaire de la règle (références globales et régionales).
    """
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def reference_values(customer_state, rule, variable):
    """Donne, pour chaque commande, la médiane et l'écart absolu médian à utiliser.

    Entrée : Series des régions clientes, règle chargée, nom de la variable.
    Sortie : couple (Series des médianes, Series des écarts absolus médians).
    Règle : la référence de la région si elle existe dans la règle ; sinon la
    référence globale (région absente, inconnue à l'apprentissage, ou en repli).
    """
    regional = rule["references_regionales"]
    medians = {state: ref[variable]["mediane"] for state, ref in regional.items()}
    mads = {state: ref[variable]["ecart_absolu_median"] for state, ref in regional.items()}
    global_ref = rule["reference_globale"][variable]
    median = customer_state.map(medians).astype("float64").fillna(global_ref["mediane"])
    mad = customer_state.map(mads).astype("float64").fillna(global_ref["ecart_absolu_median"])
    return median, mad


def stat_deviations(frame, rule):
    """Calcule l'écart robuste de chaque variable et le score statistique.

    Entrée : DataFrame avec customer_state, quality_status, delivery_days,
    freight_ratio ; règle chargée.
    Sortie : DataFrame (même index) avec ecart_delivery_days,
    ecart_freight_ratio et score_stat.
    Règle : écart = (valeur − médiane) / (1,4826 × écart absolu médian) ;
    score = maximum des deux écarts, borné à 0 par le bas. Le score augmente
    quand la livraison est plus longue ou le fret plus lourd que d'habitude
    pour la région ; une livraison rapide ou un fret léger donne 0.
    Score vide pour toute commande non éligible.
    """
    eligible = frame["quality_status"] == STATUS_OK
    result = pd.DataFrame(index=frame.index)
    for variable in STAT_VARIABLES:
        median, mad = reference_values(frame["customer_state"], rule, variable)
        deviation = (frame[variable].astype("float64") - median) / (MAD_SCALE * mad)
        result[f"ecart_{variable}"] = deviation.where(eligible)
    largest = result[[f"ecart_{variable}" for variable in STAT_VARIABLES]].max(axis=1, skipna=False)
    result["score_stat"] = np.maximum(largest, 0.0).where(eligible)
    return result


def load_iforest(model_path, features_path):
    """Lit le modèle Isolation Forest et la description de ses variables.

    Entrée : chemins de models/iforest.joblib et models/features.json.
    Sortie : couple (modèle entraîné, description des variables).
    """
    with open(features_path, encoding="utf-8") as handle:
        spec = json.load(handle)
    return joblib.load(model_path), spec


def iforest_scores(frame, model, spec):
    """Calcule le score Isolation Forest de chaque commande éligible.

    Entrée : DataFrame avec quality_status et les variables de `spec` ;
    modèle entraîné ; description des variables.
    Sortie : Series score_iforest (même index), vide pour une commande non éligible.
    Règle : scikit-learn renvoie avec `score_samples` l'opposé du score
    d'anomalie de l'article d'origine (« plus il est bas, plus c'est anormal ») ;
    on prend son opposé pour que le score AUGMENTE avec le caractère inhabituel.
    Il est compris entre 0 et 1 : proche de 1 pour une commande isolée en très
    peu de coupes, en dessous de 0,5 pour une commande ordinaire.
    """
    eligible = frame["quality_status"] == STATUS_OK
    scores = pd.Series(np.nan, index=frame.index, name="score_iforest", dtype="float64")
    if eligible.any():
        matrix = model_matrix(frame.loc[eligible], spec)
        scores.loc[eligible] = -model.score_samples(matrix)
    return scores


# Fichiers de modèles dont l'empreinte est enregistrée avec les seuils figés
MODEL_FILES = ["stat_rule.json", "iforest.joblib", "features.json"]
METHODS = ["stat", "iforest"]
DETECTION_COLUMNS = [
    "score_stat",
    "flag_stat",
    "threshold_stat",
    "score_iforest",
    "flag_iforest",
    "threshold_iforest",
    "model_version",
    "evaluated",
    "decided_at",
]


def file_sha256(path):
    """Empreinte SHA-256 d'un fichier (sert à prouver qu'un modèle n'a pas changé)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def model_fingerprints(models_dir):
    """Empreintes des trois fichiers de modèles.

    Entrée : dossier models/.
    Sortie : dictionnaire {nom du fichier: empreinte SHA-256}.
    """
    return {name: file_sha256(models_dir / name) for name in MODEL_FILES}


def score_both(frame, rule, model, spec):
    """Calcule les scores des deux méthodes.

    Entrée : DataFrame Silver ; règle statistique ; modèle Isolation Forest et sa description.
    Sortie : DataFrame (même index) avec score_stat et score_iforest, vides si non éligible.
    """
    return pd.DataFrame({
        "score_stat": stat_deviations(frame, rule)["score_stat"],
        "score_iforest": iforest_scores(frame, model, spec),
    })


def load_detectors(models_dir):
    """Charge la règle, le modèle, sa description et les seuils figés.

    Entrée : dossier models/.
    Sortie : dictionnaire {rule, model, spec, thresholds}.
    Règle : refuse de démarrer si un fichier de modèle a changé depuis le gel des
    seuils (empreinte différente) : un seuil n'a de sens qu'avec le modèle sur
    lequel il a été calibré.
    """
    thresholds_path = models_dir / "thresholds.json"
    if not thresholds_path.is_file():
        raise FileNotFoundError(f"Seuils absents : {thresholds_path}. Lancer 05_calibrate_thresholds.py.")
    with open(thresholds_path, encoding="utf-8") as handle:
        thresholds = json.load(handle)
    current = model_fingerprints(models_dir)
    changed = [name for name, digest in current.items() if thresholds["empreintes_modeles"].get(name) != digest]
    if changed:
        raise RuntimeError(f"Modèles modifiés depuis le gel des seuils : {changed}")
    model, spec = load_iforest(models_dir / "iforest.joblib", models_dir / "features.json")
    rule = load_stat_rule(models_dir / "stat_rule.json")
    return {"rule": rule, "model": model, "spec": spec, "thresholds": thresholds}


def score_and_decide(silver, detectors, decided_at):
    """Ajoute à des lignes Silver les scores, décisions et seuils des deux méthodes.

    Entrée : DataFrame Silver ; détecteurs chargés ; heure UTC de la décision.
    Sortie : DataFrame Gold (colonnes Silver + DETECTION_COLUMNS).
    Règle : evaluated = 1 pour une commande éligible, 0 sinon. Pour une commande
    non évaluée, scores et décisions restent vides (jamais 0). Décision :
    flag = 1 si score > seuil, 0 sinon.
    """
    gold = silver.copy()
    scores = score_both(silver, detectors["rule"], detectors["model"], detectors["spec"])
    evaluated = silver["quality_status"] == STATUS_OK
    for method in METHODS:
        threshold = detectors["thresholds"]["seuils"][method]
        score = scores[f"score_{method}"]
        gold[f"score_{method}"] = score
        gold[f"flag_{method}"] = (score > threshold).astype("Int64").where(evaluated)
        gold[f"threshold_{method}"] = threshold
    gold["model_version"] = detectors["thresholds"]["model_version"]
    gold["evaluated"] = evaluated.astype("Int64")
    gold["decided_at"] = pd.Timestamp(decided_at)
    return gold
