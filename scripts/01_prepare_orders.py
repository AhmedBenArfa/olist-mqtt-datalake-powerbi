"""Construit la table commande : une ligne par commande livrée, articles agrégés.

Étapes :
  1. lire les trois CSV avec des types explicites ;
  2. agréger les articles par order_id (somme des prix, somme du fret, nombre d'articles) ;
  3. joindre commandes <- agrégat (par order_id), puis <- clients (par customer_id) ;
  4. garder les commandes au statut delivered ;
  5. séparer celles qui ont une date de livraison client (rejouées) de celles qui
     n'en ont pas (tracées dans quality/hors_rejeu.csv, hors rejeu).

Sorties : work/orders_prepared.parquet, quality/hors_rejeu.csv,
quality/controles_jointures.json. Le script s'arrête avec un code non nul si un
contrôle échoue.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\01_prepare_orders.py --config config\\config.json
"""

import argparse
import json
import logging
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config, source_file  # noqa: E402

LOGGER = logging.getLogger("prepare_orders")

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
DELIVERED_STATUS = "delivered"
REASON_NO_DELIVERY_DATE = "date_livraison_absente"
# Tolérance pour comparer des sommes de nombres à virgule : seules les erreurs
# d'arrondi de l'ordinateur sont admises, pas un écart d'un centime.
SUM_TOLERANCE = 1e-6

ORDER_DATE_COLUMNS = [
    "order_purchase_timestamp",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]
OUTPUT_COLUMNS = [
    "order_id",
    "customer_id",
    "order_status",
    "order_purchase_timestamp",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
    "customer_state",
    "items_price_sum",
    "freight_sum",
    "n_items",
]


def read_orders(path):
    """Lit les commandes avec des types explicites.

    Entrée : chemin de olist_orders_dataset.csv.
    Sortie : DataFrame avec identifiants en texte et dates en horodatages.
    Règle : seules les colonnes utiles sont lues ; les dates sont converties avec
    leur format exact, une date illisible arrête le script (aucune date inventée).
    """
    columns = ["order_id", "customer_id", "order_status"] + ORDER_DATE_COLUMNS
    orders = pd.read_csv(path, usecols=columns, dtype=str, keep_default_na=False, na_values=[""])
    for column in ORDER_DATE_COLUMNS:
        orders[column] = pd.to_datetime(orders[column], format=DATE_FORMAT, errors="raise")
    return orders


def read_items(path):
    """Lit les lignes d'articles avec des types explicites.

    Entrée : chemin de olist_order_items_dataset.csv.
    Sortie : DataFrame (order_id texte, order_item_id entier, price et freight_value réels).
    """
    return pd.read_csv(
        path,
        usecols=["order_id", "order_item_id", "price", "freight_value"],
        dtype={"order_id": str, "order_item_id": "int64", "price": "float64", "freight_value": "float64"},
    )


def read_customers(path):
    """Lit les clients : la clé et la région.

    Entrée : chemin de olist_customers_dataset.csv.
    Sortie : DataFrame (customer_id, customer_state) en texte.
    """
    return pd.read_csv(
        path,
        usecols=["customer_id", "customer_state"],
        dtype=str,
        keep_default_na=False,
        na_values=[""],
    )


def aggregate_items(items):
    """Agrège les lignes d'articles au grain commande.

    Entrée : DataFrame des articles (une ligne par article acheté).
    Sortie : DataFrame avec une ligne par order_id : items_price_sum, freight_sum, n_items.
    Règle métier : la source n'a pas de colonne quantité, chaque unité est une
    ligne ; on agrège AVANT toute jointure pour ne jamais multiplier une commande.
    """
    aggregated = (
        items.groupby("order_id", as_index=False)
        .agg(
            items_price_sum=("price", "sum"),
            freight_sum=("freight_value", "sum"),
            n_items=("order_item_id", "size"),
        )
    )
    aggregated["n_items"] = aggregated["n_items"].astype("Int64")
    return aggregated


def check_one_row_per_order(frame, label, checks):
    """Vérifie qu'une table a exactement une ligne par order_id.

    Entrée : table à contrôler, libellé de l'étape, dictionnaire des contrôles à compléter.
    Sortie : True si le contrôle passe.
    """
    rows = int(len(frame))
    distinct = int(frame["order_id"].nunique())
    passed = rows == distinct
    checks[f"une_ligne_par_commande_{label}"] = {
        "lignes": rows,
        "order_id_distincts": distinct,
        "ok": passed,
    }
    LOGGER.info("Grain [%s] : %d lignes, %d order_id distincts -> %s",
                label, rows, distinct, "OK" if passed else "ÉCHEC")
    return passed


def check_sum(label, expected, observed, checks):
    """Compare deux totaux monétaires avec la tolérance d'arrondi.

    Entrée : libellé, total attendu, total observé, dictionnaire des contrôles.
    Sortie : True si l'écart est inférieur à SUM_TOLERANCE.
    """
    gap = abs(expected - observed)
    passed = math.isclose(expected, observed, rel_tol=0.0, abs_tol=SUM_TOLERANCE)
    checks[f"total_{label}"] = {
        "attendu": round(expected, 6),
        "observe": round(observed, 6),
        "ecart": gap,
        "ok": passed,
    }
    LOGGER.info("Total [%s] : attendu %.2f, observé %.2f, écart %.2e -> %s",
                label, expected, observed, gap, "OK" if passed else "ÉCHEC")
    return passed


def build_order_table(orders, items, customers, checks):
    """Assemble la table commande (tous statuts) et contrôle chaque jointure.

    Entrée : les trois tables lues, dictionnaire des contrôles à compléter.
    Sortie : DataFrame au grain commande avec agrégats et région.
    Règle : jointures gauches (aucune commande perdue) ; `validate` fait échouer
    pandas si une clé censée être unique ne l'est pas.
    """
    aggregated = aggregate_items(items)
    check_one_row_per_order(orders, "commandes_source", checks)
    check_one_row_per_order(aggregated, "agregat_articles", checks)
    # L'agrégation ne doit rien perdre ni rien créer
    check_sum("prix_articles_vs_agregat", items["price"].sum(), aggregated["items_price_sum"].sum(), checks)
    check_sum("fret_articles_vs_agregat", items["freight_value"].sum(), aggregated["freight_sum"].sum(), checks)

    # Jointure 1 : une commande a au plus une ligne d'agrégat
    with_items = orders.merge(aggregated, on="order_id", how="left", validate="one_to_one")
    check_one_row_per_order(with_items, "apres_jointure_articles", checks)

    # Jointure 2 : plusieurs commandes peuvent partager un client en théorie,
    # mais un customer_id n'a qu'une ligne dans customers
    full = with_items.merge(customers, on="customer_id", how="left", validate="many_to_one")
    check_one_row_per_order(full, "apres_jointure_clients", checks)

    # Les articles dont la commande existe doivent tous se retrouver dans la table
    known_items = items[items["order_id"].isin(orders["order_id"])]
    check_sum("prix_articles_vs_table_commande", known_items["price"].sum(), full["items_price_sum"].sum(), checks)
    check_sum("fret_articles_vs_table_commande", known_items["freight_value"].sum(), full["freight_sum"].sum(), checks)
    return full[OUTPUT_COLUMNS].sort_values("order_id").reset_index(drop=True)


def split_scope(full, items, checks, counts):
    """Restreint au périmètre livré et sépare les commandes sans date de livraison.

    Entrée : table commande complète, articles, dictionnaires de contrôles et d'effectifs.
    Sortie : (commandes rejouées, commandes hors rejeu avec motif).
    Règle : périmètre = statut delivered ; sans date de livraison client, la
    commande est tracée hors rejeu avec un motif, jamais supprimée en silence.
    """
    delivered = full[full["order_status"] == DELIVERED_STATUS]
    has_date = delivered["order_delivered_customer_date"].notna()
    prepared = delivered[has_date].reset_index(drop=True)
    out_of_replay = delivered[~has_date].copy()
    out_of_replay["quality_reason"] = REASON_NO_DELIVERY_DATE

    counts.update({
        "commandes_totales": int(len(full)),
        "commandes_livrees": int(len(delivered)),
        "livrees_avec_date_livraison": int(len(prepared)),
        "livrees_sans_date_livraison": int(len(out_of_replay)),
        "livrees_sans_article": int(delivered["n_items"].isna().sum()),
        "rejouees_sans_article": int(prepared["n_items"].isna().sum()),
        "rejouees_region_manquante": int(prepared["customer_state"].isna().sum()),
        "rejouees_sans_date_promise": int(prepared["order_estimated_delivery_date"].isna().sum()),
        "lignes_articles_du_perimetre": int(items["order_id"].isin(prepared["order_id"]).sum()),
    })

    check_one_row_per_order(prepared, "table_commande_finale", checks)
    # Contrôle demandé : totaux identiques entre les articles restreints au
    # périmètre et la table commande
    scope_items = items[items["order_id"].isin(prepared["order_id"])]
    check_sum("prix_perimetre", scope_items["price"].sum(), prepared["items_price_sum"].sum(), checks)
    check_sum("fret_perimetre", scope_items["freight_value"].sum(), prepared["freight_sum"].sum(), checks)
    lines_ok = counts["lignes_articles_du_perimetre"] == int(prepared["n_items"].sum())
    checks["nombre_articles_perimetre"] = {
        "lignes_articles": counts["lignes_articles_du_perimetre"],
        "somme_n_items": int(prepared["n_items"].sum()),
        "ok": lines_ok,
    }
    partition_ok = counts["livrees_avec_date_livraison"] + counts["livrees_sans_date_livraison"] == counts["commandes_livrees"]
    checks["partition_livrees"] = {"ok": partition_ok}
    return prepared, out_of_replay


def write_outputs(config, prepared, out_of_replay, report):
    """Écrit la table commande, le fichier hors rejeu et le rapport de contrôles.

    Entrée : configuration, les deux tables, le rapport (contrôles + effectifs).
    Sortie : aucune ; les fichiers sont remplacés à chaque exécution (idempotence).
    """
    work_dir = config["resolved_paths"]["work"]
    quality_dir = config["resolved_paths"]["quality"]
    work_dir.mkdir(parents=True, exist_ok=True)
    quality_dir.mkdir(parents=True, exist_ok=True)

    prepared_path = work_dir / "orders_prepared.parquet"
    prepared.to_parquet(prepared_path, index=False)
    LOGGER.info("Écrit : %s (%d lignes)", prepared_path, len(prepared))

    out_path = quality_dir / "hors_rejeu.csv"
    out_of_replay.to_csv(out_path, index=False, encoding="utf-8", date_format=DATE_FORMAT)
    LOGGER.info("Écrit : %s (%d lignes)", out_path, len(out_of_replay))

    report_path = quality_dir / "controles_jointures.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", report_path)


def main():
    """Point d'entrée : lecture, agrégation, jointures, périmètre, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    LOGGER.info("Lecture des trois CSV de %s", config["resolved_paths"]["source"])
    orders = read_orders(source_file(config, "orders"))
    items = read_items(source_file(config, "order_items"))
    customers = read_customers(source_file(config, "customers"))
    LOGGER.info("Lu : %d commandes, %d lignes d'articles, %d clients",
                len(orders), len(items), len(customers))

    checks, counts = {}, {}
    full = build_order_table(orders, items, customers, checks)
    prepared, out_of_replay = split_scope(full, items, checks, counts)
    for name, value in counts.items():
        LOGGER.info("Effectif %-32s %d", name, value)

    all_ok = all(check["ok"] for check in checks.values())
    report = {"tous_controles_ok": all_ok, "effectifs": counts, "controles": checks}
    write_outputs(config, prepared, out_of_replay, report)

    if not all_ok:
        failed = [name for name, check in checks.items() if not check["ok"]]
        LOGGER.error("Contrôles échoués : %s", ", ".join(failed))
        return 1
    LOGGER.info("Tous les contrôles sont passés (%d contrôles).", len(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
