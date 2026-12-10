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
"""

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
