"""Contrôles transverses de toute la chaîne, et valeurs de référence pour Power BI.

Chaque contrôle renvoie OK ou ÉCHEC ; le script se termine en erreur si un seul
contrôle échoue. Un contrôle dont l'entrée n'existe pas encore (par exemple
l'export avant le choix du modèle) est affiché « NON APPLICABLE », sans faire
échouer le script.

Contrôles :
  - order_id unique dans la table commande, Silver, Gold et le fait exporté ;
  - totaux prix et fret identiques : source restreinte au périmètre = table
    commande, puis table commande = Silver = Gold = export sur les commandes publiées ;
  - aucune commande perdue : Silver contient toutes les commandes publiées ;
  - aucun jour dans deux périodes ; effectifs du manifeste cohérents ;
  - score présent si et seulement si la commande est éligible ;
  - export : aucune ligne injectée, un seul run_id, un seul modèle, intégrité
    référentielle vers les dimensions ;
  - seuils figés avant tout résultat portant sur le test.

Valeurs de référence : les mesures prévues dans Power BI, recalculées en Python
sur le fait exporté, pour comparer avec les cartes du rapport.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\run_checks.py --config config\\config.json
"""

import argparse
import importlib.util
import json
import logging
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import lake_io  # noqa: E402
from common.config import load_config, source_file  # noqa: E402
from common.quality import STATUS_OK  # noqa: E402

LOGGER = logging.getLogger("run_checks")

NOT_APPLICABLE = None
NATIVE = "natif"
# Tolérance d'arrondi des sommes de montants en virgule flottante
SUM_TOLERANCE = 1e-6
TEST_RESULT_FILES = ["evaluation.json", "evaluation_alterations.csv", "evaluation_croisement_retard.csv",
                     "cas_examines.csv"]


def load_prepare_module():
    """Charge 01_prepare_orders.py pour relire les sources avec les mêmes fonctions."""
    path = Path(__file__).resolve().parent / "01_prepare_orders.py"
    spec = importlib.util.spec_from_file_location("prepare_orders", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def same_sum(a, b):
    """Vrai si deux sommes de montants sont égales à l'arrondi flottant près."""
    return math.isclose(a, b, rel_tol=SUM_TOLERANCE, abs_tol=SUM_TOLERANCE)


def amounts(frame):
    """Somme des prix et du fret d'une table au grain commande."""
    return float(frame["items_price_sum"].sum()), float(frame["freight_sum"].sum())


def check_source_vs_table(config, table):
    """Source restreinte au périmètre (livrées avec date) = table commande.

    Entrée : configuration, table commande (work/orders_split.parquet).
    Sortie : dictionnaire de contrôles.
    """
    prepare = load_prepare_module()
    orders = prepare.read_orders(source_file(config, "orders"))
    items = prepare.read_items(source_file(config, "order_items"))
    scope = orders[(orders["order_status"] == "delivered") & orders["order_delivered_customer_date"].notna()]
    items_in_scope = items[items["order_id"].isin(scope["order_id"])]
    price, freight = amounts(table)
    return {
        "source_perimetre_eq_table_prix": same_sum(float(items_in_scope["price"].sum()), price),
        "source_perimetre_eq_table_fret": same_sum(float(items_in_scope["freight_value"].sum()), freight),
        "source_perimetre_meme_commandes": set(scope["order_id"]) == set(table["order_id"]),
    }


def check_periods(table, manifest):
    """Aucun jour dans deux périodes ; effectifs du manifeste = table."""
    day = table["order_delivered_customer_date"].dt.normalize()
    counts = table["periode"].value_counts().to_dict()
    return {
        "aucun_jour_dans_deux_periodes": bool((table.groupby(day)["periode"].nunique() == 1).all()),
        "effectifs_manifeste_coherents": all(
            counts.get(name, 0) == info["effectif"] for name, info in manifest["periodes"].items()
        ) and sum(counts.values()) == manifest["total"],
    }


def check_layers(table, silver, gold, published_ids):
    """Unicité, complétude et totaux dans Silver et Gold du rejeu natif."""
    published = table[table["order_id"].isin(published_ids)]
    price, freight = amounts(published)
    silver_price, silver_freight = amounts(silver)
    gold_price, gold_freight = amounts(gold)
    eligible = gold["quality_status"] == STATUS_OK
    scored = gold["score_stat"].notna() & gold["score_iforest"].notna()
    unscored = gold["score_stat"].isna() & gold["score_iforest"].isna()
    return {
        "order_id_unique_table": bool(table["order_id"].is_unique),
        "order_id_unique_silver": bool(silver["order_id"].is_unique),
        "order_id_unique_gold": bool(gold["order_id"].is_unique),
        "aucune_commande_publiee_perdue": set(published_ids) == set(silver["order_id"]),
        "silver_et_gold_memes_commandes": set(silver["order_id"]) == set(gold["order_id"]),
        "table_eq_silver_prix": same_sum(price, silver_price),
        "table_eq_silver_fret": same_sum(freight, silver_freight),
        "silver_eq_gold_prix": same_sum(silver_price, gold_price),
        "silver_eq_gold_fret": same_sum(silver_freight, gold_freight),
        "score_present_si_eligible": bool(scored[eligible].all()),
        "score_vide_si_non_eligible": bool(unscored[~eligible].all()),
        "evaluated_egal_eligible": bool(((gold["evaluated"] == 1) == eligible).all()),
    }


def check_export(export_dir, gold, run_id):
    """Contrôles du fait exporté et de ses dimensions (non applicable si absent).

    Sortie : (contrôles, fait, dimension date) ; fait et dimension à None si absents.
    """
    fact_path = export_dir / "fact_commandes.csv"
    if not fact_path.is_file():
        return {"export_present": NOT_APPLICABLE}, None, None
    fact = pd.read_csv(fact_path, dtype={"order_id": str, "customer_state": str, "delivered_date": str})
    dim_date = pd.read_csv(export_dir / "dim_date_livraison.csv", dtype=str)
    dim_region = pd.read_csv(export_dir / "dim_region.csv", dtype=str)
    native_events = set(gold["event_id"])
    price, freight = amounts(gold)
    fact_price, fact_freight = amounts(fact)
    checks = {
        "order_id_unique_export": bool(fact["order_id"].is_unique),
        "export_un_seul_run_id": fact["run_id"].nunique() == 1 and fact["run_id"].iloc[0] == run_id,
        "export_un_seul_modele": fact["model_name"].nunique() == 1,
        "export_aucune_ligne_injectee": bool(fact["event_id"].isin(native_events).all()),
        "export_memes_commandes_que_gold": set(fact["order_id"]) == set(gold["order_id"]),
        "gold_eq_export_prix": same_sum(price, fact_price),
        "gold_eq_export_fret": same_sum(freight, fact_freight),
        "cle_date_unique": bool(dim_date["date"].is_unique),
        "cle_region_unique": bool(dim_region["customer_state"].is_unique),
        "fait_vers_dim_date": bool(fact["delivered_date"].isin(dim_date["date"]).all()),
        "fait_vers_dim_region": bool(fact["customer_state"].dropna().isin(dim_region["customer_state"]).all()),
    }
    return checks, fact, dim_date


def check_threshold_order(models_dir, results_dir):
    """Les seuils ont été figés avant tout fichier de résultats sur le test."""
    thresholds = json.loads((models_dir / "thresholds.json").read_text(encoding="utf-8"))
    frozen_at = datetime.fromisoformat(thresholds["date_calibration_utc"])
    present = [results_dir / name for name in TEST_RESULT_FILES if (results_dir / name).is_file()]
    if not present:
        return {"seuils_figes_avant_resultats_test": NOT_APPLICABLE}
    written = [datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc) for path in present]
    return {"seuils_figes_avant_resultats_test": all(frozen_at < moment for moment in written)}


def reference_values(fact):
    """Valeurs des mesures Power BI recalculées sur le fait exporté.

    Entrée : DataFrame du fait.
    Sortie : dictionnaire mesure -> valeur, avec le dénominateur de chacune.
    """
    evaluated = fact["evaluated"] == 1
    both_dates = fact["is_late"].notna()
    late = fact["is_late"] == 1
    return {
        "commandes_livrees": int(fact["order_id"].nunique()),
        "duree_moyenne_livraison_jours": round(float(fact["delivery_days"].mean()), 4),
        "duree_mediane_livraison_jours": round(float(fact["delivery_days"].median()), 4),
        "taux_livraison_a_l_heure": round(float((fact.loc[both_dates, "is_late"] == 0).mean()), 6),
        "commandes_avec_deux_dates_valides": int(both_dates.sum()),
        "commandes_en_retard": int(late.sum()),
        "taux_de_retard": round(float((fact.loc[both_dates, "is_late"] == 1).mean()), 6),
        "jours_de_retard_moyens_si_retard": round(float(fact.loc[late, "late_days"].mean()), 4),
        "fret_total": round(float(fact["freight_sum"].sum()), 2),
        "valeur_articles_totale": round(float(fact["items_price_sum"].sum()), 2),
        "ratio_de_fret": round(float(fact["freight_sum"].sum() / fact["items_price_sum"].sum()), 6),
        "fret_moyen_par_commande": round(float(fact["freight_sum"].sum() / fact["order_id"].nunique()), 4),
        "commandes_evaluees": int(evaluated.sum()),
        "commandes_signalees": int((fact["decision"] == "signalee").sum()),
        "taux_alertes": round(float((fact.loc[evaluated, "decision"] == "signalee").mean()), 6),
        "commandes_non_evaluees": int((~evaluated).sum()),
        "commandes_non_eligibles": int((fact["quality_status"] == "non_eligible").sum()),
        "commandes_sans_date_promise": int(fact["estimated_date"].isna().sum()),
    }


def reference_methods(comparison):
    """Valeurs des mesures de la page « Méthodes et contrôles », sur comparaison_methodes.csv.

    Entrée : DataFrame de comparaison (une ligne par commande, décisions des deux méthodes).
    Sortie : effectifs signalés par méthode, accord, taux d'alertes de chaque méthode
    (signalées / commandes notées par cette méthode).
    """
    stat, iforest = comparison["flag_stat"] == 1, comparison["flag_iforest"] == 1
    return {
        "commandes_comparees": int(len(comparison)),
        "signalees_isolation_forest": int(iforest.sum()),
        "signalees_regle_statistique": int(stat.sum()),
        "signalees_par_les_deux": int((stat & iforest).sum()),
        "taux_alertes_isolation_forest": round(float(iforest.sum() / comparison["flag_iforest"].notna().sum()), 6),
        "taux_alertes_regle_statistique": round(float(stat.sum() / comparison["flag_stat"].notna().sum()), 6),
    }


def main():
    """Point d'entrée : chargement, contrôles, valeurs de référence, résumé."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", help="Rejeu natif contrôlé (défaut : export.run_id)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    run_id = args.run_id or config["export"]["run_id"]
    if not run_id:
        LOGGER.error("Rejeu natif non fixé : export.run_id ou --run-id")
        return 1

    paths = config["resolved_paths"]
    table = pd.read_parquet(paths["work"] / "orders_split.parquet")
    manifest = json.loads((paths["models"] / "manifest_periodes.json").read_text(encoding="utf-8"))
    silver = lake_io.read_partition(lake_io.partition_dir(paths["datalake"], "silver", NATIVE, run_id))
    gold = lake_io.read_partition(lake_io.partition_dir(paths["datalake"], "gold", NATIVE, run_id))
    publisher = json.loads((paths["results"] / f"publisher_{run_id}.json").read_text(encoding="utf-8"))
    published_ids = set()
    for lot in publisher["lots"]:
        if lot["scenario"] != NATIVE:
            continue
        mask = pd.Series(True, index=table.index)
        if lot["filtres"]["from_date"]:
            mask &= table["order_delivered_customer_date"].dt.normalize() >= pd.Timestamp(lot["filtres"]["from_date"])
        if lot["filtres"]["to_date"]:
            mask &= table["order_delivered_customer_date"].dt.normalize() <= pd.Timestamp(lot["filtres"]["to_date"])
        if lot["filtres"]["limit"] is None:
            published_ids |= set(table.loc[mask, "order_id"])
        else:
            ordered = table[mask].sort_values(["order_delivered_customer_date", "order_id"])
            published_ids |= set(ordered["order_id"].head(lot["filtres"]["limit"]))
    LOGGER.info("Rejeu %s : %d commandes publiées, %d en Silver, %d en Gold", run_id, len(published_ids),
                len(silver), len(gold))

    checks = {}
    checks.update(check_source_vs_table(config, table))
    checks.update(check_periods(table, manifest))
    checks.update(check_layers(table, silver, gold, published_ids))
    export_checks, fact, dim_date = check_export(paths["datalake"] / "gold" / "export", gold, run_id)
    checks.update(export_checks)
    checks.update(check_threshold_order(paths["models"], paths["results"]))

    for name, passed in checks.items():
        label = "NON APPLICABLE" if passed is NOT_APPLICABLE else ("OK" if passed else "ÉCHEC")
        LOGGER.info("Contrôle %-40s %s", name, label)
    report = {"run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "controles": {k: ("non_applicable" if v is NOT_APPLICABLE else bool(v)) for k, v in checks.items()}}
    if fact is not None:
        # Toutes périodes (pages sans segment) et période de test seule (segment periode = test)
        test_days = dim_date.loc[dim_date["periode"] == "test", "date"]
        test_fact = fact[fact["delivered_date"].isin(test_days)]
        comparison = pd.read_csv(paths["datalake"] / "gold" / "export" / "comparaison_methodes.csv",
                                 dtype={"order_id": str})
        report["valeurs_reference_powerbi"] = {
            "toutes_periodes": {**reference_values(fact), **reference_methods(comparison)},
            "periode_test": {**reference_values(test_fact),
                             **reference_methods(comparison[comparison["order_id"].isin(test_fact["order_id"])])},
            # Livrées sans date de livraison : hors du fait, donc hors des segments de période
            "commandes_hors_rejeu": int(len(pd.read_csv(paths["quality"] / "hors_rejeu.csv"))),
        }
        for scope, values in report["valeurs_reference_powerbi"].items():
            for name, value in (values.items() if isinstance(values, dict) else [(scope, values)]):
                LOGGER.info("Référence Power BI [%s] %-36s %s", scope, name, value)
    (paths["results"] / "controles.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", paths["results"] / "controles.json")

    failed = [name for name, passed in checks.items() if passed is not NOT_APPLICABLE and not passed]
    if failed:
        LOGGER.error("Contrôles en échec : %s", failed)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
