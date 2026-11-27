"""Profil des trois CSV Olist : structure, types, valeurs manquantes, unicité.

Ce script ne transforme rien : il lit les fichiers de `source/` et écrit un
constat chiffré dans `quality/profil_sources.json`. Tous les chiffres du
dictionnaire des données (`docs/dictionnaire_donnees.md`) viennent de ce fichier.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\00_profile_sources.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config, source_file  # noqa: E402

LOGGER = logging.getLogger("profil_sources")

# Colonnes à convertir pour vérifier qu'elles sont lisibles dans leur vrai type
DATE_COLUMNS = {
    "orders": [
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ],
    "order_items": ["shipping_limit_date"],
    "customers": [],
}
NUMERIC_COLUMNS = {
    "orders": [],
    "order_items": ["order_item_id", "price", "freight_value"],
    "customers": [],
}


def read_raw(path):
    """Lit un CSV en gardant toutes les colonnes en texte.

    Entrée : chemin du CSV.
    Sortie : DataFrame de chaînes ; une cellule vide devient une valeur manquante.
    Règle : lecture en texte pour constater les valeurs telles qu'elles sont,
    sans conversion implicite de pandas.
    """
    return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])


def profile_columns(frame, table):
    """Décrit chaque colonne : manquants, valeurs distinctes, conversion de type.

    Entrée : DataFrame brut (texte) et nom logique de la table.
    Sortie : dictionnaire {colonne: indicateurs}.
    Règle : une valeur présente mais impossible à convertir est comptée
    à part (`non_convertibles`), elle n'est jamais remplacée.
    """
    result = {}
    for column in frame.columns:
        series = frame[column]
        info = {
            "type_lu": "texte",
            "manquants": int(series.isna().sum()),
            "taux_manquants": round(float(series.isna().mean()), 6),
            "distincts": int(series.nunique(dropna=True)),
        }
        if column in DATE_COLUMNS[table]:
            converted = pd.to_datetime(series, format="%Y-%m-%d %H:%M:%S", errors="coerce")
            info["type_lu"] = "horodatage AAAA-MM-JJ HH:MM:SS"
            info["non_convertibles"] = int((converted.isna() & series.notna()).sum())
            info["minimum"] = str(converted.min())
            info["maximum"] = str(converted.max())
        elif column in NUMERIC_COLUMNS[table]:
            converted = pd.to_numeric(series, errors="coerce")
            info["type_lu"] = "nombre"
            info["non_convertibles"] = int((converted.isna() & series.notna()).sum())
            info["minimum"] = float(converted.min())
            info["maximum"] = float(converted.max())
            info["negatifs"] = int((converted < 0).sum())
            info["zeros"] = int((converted == 0).sum())
        result[column] = info
    return result


def profile_items_grain(items):
    """Mesure le grain de la table des articles (une ligne = un article).

    Entrée : DataFrame brut de `order_items`.
    Sortie : dictionnaire d'indicateurs sur le nombre de lignes par commande.
    Règle métier : la source n'a pas de colonne quantité ; deux unités du même
    produit apparaissent sur deux lignes (order_item_id 1, 2, ...). C'est pour
    cela qu'il faut agréger par order_id avant toute jointure.
    """
    lines_per_order = items.groupby("order_id").size()
    repeated_product = items.groupby(["order_id", "product_id"]).size()
    numbering = items.assign(rang=pd.to_numeric(items["order_item_id"]))
    numbering_ok = numbering.groupby("order_id")["rang"].apply(
        lambda ranks: sorted(ranks.tolist()) == list(range(1, len(ranks) + 1))
    )
    return {
        "lignes": int(len(items)),
        "commandes_distinctes": int(lines_per_order.size),
        "commandes_a_une_ligne": int((lines_per_order == 1).sum()),
        "commandes_a_plusieurs_lignes": int((lines_per_order > 1).sum()),
        "lignes_par_commande_max": int(lines_per_order.max()),
        "repartition_lignes_par_commande": {
            str(k): int(v) for k, v in lines_per_order.value_counts().sort_index().items()
        },
        "couples_commande_produit_repetes": int((repeated_product > 1).sum()),
        "colonne_quantite_presente": "quantity" in items.columns,
        "numerotation_order_item_id_continue": bool(numbering_ok.all()),
        "doublons_order_id_order_item_id": int(
            items.duplicated(subset=["order_id", "order_item_id"]).sum()
        ),
    }


def profile_orders(orders):
    """Indicateurs propres aux commandes : unicité, statuts, périmètre livré.

    Entrée : DataFrame brut de `orders`.
    Sortie : dictionnaire d'indicateurs.
    """
    delivered = orders[orders["order_status"] == "delivered"]
    return {
        "lignes": int(len(orders)),
        "order_id_distincts": int(orders["order_id"].nunique()),
        "order_id_unique": bool(orders["order_id"].is_unique),
        "repartition_statuts": {
            k: int(v) for k, v in orders["order_status"].value_counts().items()
        },
        "livrees": int(len(delivered)),
        "livrees_avec_date_livraison_client": int(
            delivered["order_delivered_customer_date"].notna().sum()
        ),
        "livrees_sans_date_livraison_client": int(
            delivered["order_delivered_customer_date"].isna().sum()
        ),
        "livrees_sans_date_promise": int(
            delivered["order_estimated_delivery_date"].isna().sum()
        ),
        "non_livrees_avec_date_livraison_client": int(
            (
                (orders["order_status"] != "delivered")
                & orders["order_delivered_customer_date"].notna()
            ).sum()
        ),
    }


def profile_customers(customers):
    """Indicateurs propres aux clients : unicité de la clé et régions.

    Entrée : DataFrame brut de `customers`.
    Sortie : dictionnaire d'indicateurs.
    """
    return {
        "lignes": int(len(customers)),
        "customer_id_unique": bool(customers["customer_id"].is_unique),
        "regions_distinctes": int(customers["customer_state"].nunique()),
        "liste_regions": sorted(customers["customer_state"].dropna().unique().tolist()),
    }


def profile_keys(orders, items, customers):
    """Vérifie la correspondance des clés entre les trois tables.

    Entrée : les trois DataFrames bruts.
    Sortie : dictionnaire de compteurs de clés orphelines.
    Règle : ces compteurs annoncent ce que les jointures de l'étape 01
    devront tracer (commandes sans article, clients sans région).
    """
    order_ids = set(orders["order_id"])
    item_order_ids = set(items["order_id"])
    customer_ids = set(customers["customer_id"])
    delivered_ids = set(orders.loc[orders["order_status"] == "delivered", "order_id"])
    return {
        "articles_sans_commande": len(item_order_ids - order_ids),
        "commandes_sans_article": len(order_ids - item_order_ids),
        "livrees_sans_article": len(delivered_ids - item_order_ids),
        "commandes_sans_client": int((~orders["customer_id"].isin(customer_ids)).sum()),
        "clients_par_commande_max": int(orders.groupby("customer_id").size().max()),
    }


def main():
    """Point d'entrée : lit la configuration, profile les sources, écrit le JSON."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    tables = {}
    for name in ("orders", "order_items", "customers"):
        path = source_file(config, name)
        LOGGER.info("Lecture de %s", path)
        tables[name] = read_raw(path)
        LOGGER.info("  %d lignes, %d colonnes", *tables[name].shape)

    profile = {
        "fichiers": {
            name: {
                "fichier": config["source_files"][name],
                "lignes": int(len(frame)),
                "colonnes": list(frame.columns),
                "detail_colonnes": profile_columns(frame, name),
            }
            for name, frame in tables.items()
        },
        "commandes": profile_orders(tables["orders"]),
        "grain_articles": profile_items_grain(tables["order_items"]),
        "clients": profile_customers(tables["customers"]),
        "cles": profile_keys(tables["orders"], tables["order_items"], tables["customers"]),
    }

    output = config["resolved_paths"]["quality"] / "profil_sources.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Profil écrit dans %s", output)

    # Contrôles bloquants : sans clés uniques, aucune jointure fiable n'est possible
    failures = []
    if not profile["commandes"]["order_id_unique"]:
        failures.append("order_id n'est pas unique dans orders")
    if not profile["clients"]["customer_id_unique"]:
        failures.append("customer_id n'est pas unique dans customers")
    if profile["grain_articles"]["doublons_order_id_order_item_id"]:
        failures.append("couple (order_id, order_item_id) répété dans order_items")
    for message in failures:
        LOGGER.error("Contrôle échoué : %s", message)
    if failures:
        return 1
    LOGGER.info("Contrôles d'unicité des clés : OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
