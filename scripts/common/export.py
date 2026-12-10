"""Format des exports CSV pour Power BI (fact_commandes.csv).

Une seule définition du fait, utilisée par le subscriber (ajout en ligne) et par
08_export_gold.py (reconstruction complète), pour que les deux produisent
exactement les mêmes lignes.

Format : UTF-8, séparateur virgule, point décimal, dates AAAA-MM-JJ,
horodatages AAAA-MM-JJ HH:MM:SS, valeur absente = champ vide.
"""

import pandas as pd

FACT_COLUMNS = [
    "order_id",
    "event_id",
    "run_id",
    "order_purchase_timestamp",
    "order_delivered_customer_date",
    "delivered_date",
    "estimated_date",
    "customer_state",
    "items_price_sum",
    "freight_sum",
    "n_items",
    "delivery_days",
    "is_late",
    "late_days",
    "quality_status",
    "quality_reason",
    "evaluated",
    "model_name",
    "model_version",
    "score",
    "threshold",
    "decision",
]
MODEL_NAMES = ["stat", "iforest"]
DATE_COLUMNS = ["delivered_date", "estimated_date"]
TIMESTAMP_COLUMNS = ["order_purchase_timestamp", "order_delivered_customer_date"]
DATE_FORMAT = "%Y-%m-%d"
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
FLAGGED, NOT_FLAGGED = "signalee", "non_signalee"


def gold_to_fact(gold, model_name):
    """Construit les lignes du fait à partir de lignes Gold, pour le modèle retenu.

    Entrée : DataFrame Gold ; nom du modèle retenu (`stat` ou `iforest`).
    Sortie : DataFrame aux colonnes FACT_COLUMNS, dates déjà mises en texte.
    Règle : score, seuil et décision viennent du seul modèle retenu ; décision
    vide pour une commande non évaluée (jamais « non signalée » par défaut).
    """
    if model_name not in MODEL_NAMES:
        raise ValueError(f"Modèle retenu inconnu : {model_name!r} (attendu : {MODEL_NAMES})")
    fact = gold.copy()
    fact["model_name"] = model_name
    fact["score"] = gold[f"score_{model_name}"]
    fact["threshold"] = gold[f"threshold_{model_name}"]
    flag = gold[f"flag_{model_name}"]
    fact["decision"] = flag.map({1: FLAGGED, 0: NOT_FLAGGED}).astype("object").where(flag.notna(), None)
    for column in DATE_COLUMNS:
        fact[column] = fact[column].dt.strftime(DATE_FORMAT)
    for column in TIMESTAMP_COLUMNS:
        fact[column] = fact[column].dt.strftime(TIMESTAMP_FORMAT)
    return fact[FACT_COLUMNS]


def append_fact(path, fact):
    """Ajoute des lignes au fichier du fait (en-tête écrit une seule fois).

    Entrée : chemin de fact_commandes.csv, lignes au format FACT_COLUMNS.
    Sortie : nombre de lignes ajoutées.
    Règle : mode ajout ; les lignes existantes ne sont jamais réécrites.
    """
    if fact.empty:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.is_file() or path.stat().st_size == 0
    fact.to_csv(path, mode="a", header=write_header, index=False, encoding="utf-8", na_rep="",
                lineterminator="\n")
    return len(fact)
