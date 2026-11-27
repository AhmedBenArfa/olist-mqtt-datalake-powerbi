"""Contrat du message MQTT, validation des messages reçus et statuts de qualité.

Trois niveaux à ne jamais confondre :
  - rejet        : message illisible ou structure invalide -> bronze/rejets, motif ;
  - non éligible : message valide mais variables inutilisables -> gardé en
                   Silver avec quality_status = non_eligible, motif, score vide ;
  - éligible     : tout le reste -> quality_status = ok, la commande sera notée.
"""

import json
import math
import re
from datetime import datetime

import numpy as np
import pandas as pd

# Ordre des champs du message (contrat partagé par le publisher et le subscriber)
MESSAGE_FIELDS = [
    "event_id",
    "run_id",
    "scenario",
    "order_id",
    "published_at",
    "order_purchase_timestamp",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
    "customer_state",
    "items_price_sum",
    "freight_sum",
    "n_items",
]
REQUIRED_FIELDS = ["event_id", "run_id", "scenario", "order_id"]
SOURCE_TIMESTAMP_FIELDS = [
    "order_purchase_timestamp",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]
AMOUNT_FIELDS = ["items_price_sum", "freight_sum"]
SCENARIOS = ["natif", "injecte"]
SOURCE_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
# run_id sert de nom de dossier : lettres, chiffres, tiret et souligné uniquement
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

STATUS_OK = "ok"
STATUS_NOT_ELIGIBLE = "non_eligible"


def make_event_id(run_id, order_id):
    """Construit l'identifiant d'événement d'une commande dans un rejeu.

    Entrée : run_id et order_id.
    Sortie : texte `run_id:order_id`.
    Règle : déterministe ; la même commande republiée dans le même rejeu a le
    même event_id, ce qui permet de reconnaître un doublon de transport.
    """
    return f"{run_id}:{order_id}"


def _read_text(payload, field, required):
    """Lit un champ texte : renvoie (valeur, motif de rejet ou None)."""
    value = payload.get(field)
    if value is None or value == "":
        return None, (f"champ_obligatoire_absent:{field}" if required else None)
    if not isinstance(value, str):
        return None, f"type_illisible:{field}"
    return value, None


def _read_source_timestamp(payload, field):
    """Lit un horodatage de la source (format AAAA-MM-JJ HH:MM:SS) ou nul."""
    value = payload.get(field)
    if value is None:
        return None, None
    try:
        return datetime.strptime(value, SOURCE_TIMESTAMP_FORMAT), None
    except (TypeError, ValueError):
        return None, f"type_illisible:{field}"


def _read_amount(payload, field):
    """Lit un montant : nombre (même non fini) ou nul ; un texte est illisible."""
    value = payload.get(field)
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, f"type_illisible:{field}"
    return float(value), None


def _read_count(payload, field):
    """Lit un nombre d'articles : entier ou nul."""
    value = payload.get(field)
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, f"type_illisible:{field}"
    if isinstance(value, int):
        return value, None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value), None
    return None, f"type_illisible:{field}"


def parse_message(raw):
    """Valide un message brut et le convertit en enregistrement typé.

    Entrée : charge utile reçue (bytes).
    Sortie : (enregistrement, None) si le message est lisible,
             (None, motif) s'il doit être rejeté.
    Règle : on rejette seulement ce qui empêche de lire le message (encodage,
    JSON, structure, champ obligatoire, type). Une valeur absente ou incohérente
    mais lisible n'est PAS un rejet : elle donnera une commande non éligible.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "encodage_illisible"
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None, "json_illisible"
    if not isinstance(payload, dict):
        return None, "structure_invalide"

    record = {}
    for field in REQUIRED_FIELDS:
        record[field], reason = _read_text(payload, field, required=True)
        if reason:
            return None, reason
    if record["scenario"] not in SCENARIOS:
        return None, "scenario_inconnu"
    if not RUN_ID_PATTERN.match(record["run_id"]):
        return None, "run_id_invalide"

    published_at, reason = _read_text(payload, "published_at", required=False)
    if reason:
        return None, reason
    try:
        record["published_at"] = datetime.fromisoformat(published_at) if published_at else None
    except ValueError:
        return None, "type_illisible:published_at"

    for field in SOURCE_TIMESTAMP_FIELDS:
        record[field], reason = _read_source_timestamp(payload, field)
        if reason:
            return None, reason
    record["customer_state"], reason = _read_text(payload, "customer_state", required=False)
    if reason:
        return None, reason
    for field in AMOUNT_FIELDS:
        record[field], reason = _read_amount(payload, field)
        if reason:
            return None, reason
    record["n_items"], reason = _read_count(payload, "n_items")
    if reason:
        return None, reason
    return record, None


def extract_partition(raw, unknown):
    """Trouve le scénario et le run_id d'un message, même s'il est rejeté.

    Entrée : charge utile brute (bytes), libellé à utiliser si l'information manque.
    Sortie : (scenario, run_id) ; `unknown` pour chaque valeur illisible.
    Règle : Bronze garde TOUS les messages ; il faut donc savoir où ranger un
    message rejeté. Seules des valeurs sûres sont utilisées comme noms de dossier.
    """
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return unknown, unknown
    if not isinstance(payload, dict):
        return unknown, unknown
    scenario = payload.get("scenario")
    run_id = payload.get("run_id")
    scenario = scenario if scenario in SCENARIOS else unknown
    run_id = run_id if isinstance(run_id, str) and RUN_ID_PATTERN.match(run_id) else unknown
    return scenario, run_id


def records_to_frame(records):
    """Assemble des enregistrements validés en table typée.

    Entrée : liste de dictionnaires (sortie de parse_message + received_at).
    Sortie : DataFrame avec dates en horodatages et n_items en entier nullable.
    """
    frame = pd.DataFrame.from_records(records, columns=MESSAGE_FIELDS + ["received_at"])
    for field in SOURCE_TIMESTAMP_FIELDS:
        frame[field] = pd.to_datetime(frame[field])
    for field in ["published_at", "received_at"]:
        frame[field] = pd.to_datetime(frame[field], utc=True)
    for field in AMOUNT_FIELDS:
        frame[field] = frame[field].astype("float64")
    frame["n_items"] = frame["n_items"].astype("Int64")
    frame["customer_state"] = frame["customer_state"].astype("str").mask(frame["customer_state"].isna())
    return frame


def assess_quality(frame):
    """Attribue à chaque commande son statut de qualité et son motif.

    Entrée : DataFrame Silver (champs du message typés + variables calculées).
    Sortie : copie avec quality_status, quality_reason, region_known.
    Règle : une commande est éligible si ses dates d'achat et de livraison sont
    présentes, la livraison n'est pas antérieure à l'achat, les montants sont
    finis et non négatifs, la valeur des articles est strictement positive et
    n_items ≥ 1. Sinon : non_eligible avec le PREMIER motif rencontré dans
    l'ordre ci-dessous. Une région absente ne rend pas non éligible.
    """
    result = frame.copy()
    price = result["items_price_sum"]
    freight = result["freight_sum"]
    amounts_finite = np.isfinite(price.to_numpy(dtype="float64", na_value=np.nan)) & np.isfinite(
        freight.to_numpy(dtype="float64", na_value=np.nan)
    )
    n_items = result["n_items"]
    no_item = (n_items.isna() | (n_items < 1)).to_numpy(dtype=bool, na_value=True)

    conditions = [
        result["order_purchase_timestamp"].isna().to_numpy(),
        result["order_delivered_customer_date"].isna().to_numpy(),
        (result["order_delivered_customer_date"] < result["order_purchase_timestamp"]).to_numpy(),
        no_item,
        ~amounts_finite,
        ((price < 0) | (freight < 0)).to_numpy(dtype=bool, na_value=False),
        (price == 0).to_numpy(dtype=bool, na_value=False),
    ]
    reasons = [
        "date_achat_absente",
        "date_livraison_absente",
        "livraison_avant_achat",
        "sans_article",
        "montant_non_fini",
        "montant_negatif",
        "valeur_articles_nulle",
    ]
    reason = np.select(conditions, reasons, default="")
    result["quality_reason"] = pd.Series(reason, index=result.index).replace("", None)
    result["quality_status"] = np.where(result["quality_reason"].isna(), STATUS_OK, STATUS_NOT_ELIGIBLE)
    result["region_known"] = result["customer_state"].notna().astype("Int64")
    return result
