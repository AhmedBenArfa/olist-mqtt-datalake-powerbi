"""Reconstruit les exports CSV pour Power BI à partir de Gold.

Lit la partition Gold du rejeu natif retenu et réécrit entièrement les quatre
fichiers de datalake/gold/export/ (reconstruction idempotente : relancer le
script donne les mêmes fichiers) :
  - fact_commandes.csv       une ligne par commande, modèle retenu uniquement ;
  - dim_date_livraison.csv   un jour par ligne, du premier jour livré au dernier
                             jour de la période de test, avec la période ;
  - dim_region.csv           une ligne par région présente dans le fait ;
  - comparaison_methodes.csv scores et décisions des deux méthodes (hors modèle BI).

Ne pas lancer pendant qu'un subscriber alimente l'export en ligne du même rejeu.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\08_export_gold.py --config config\\config.json --run-id <run_id>
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import lake_io  # noqa: E402
from common.config import load_config  # noqa: E402
from common.export import DATE_FORMAT, FACT_COLUMNS, MODEL_NAMES, gold_to_fact  # noqa: E402

LOGGER = logging.getLogger("export_gold")

NATIVE = "natif"
COMPARISON_COLUMNS = ["order_id", "score_stat", "flag_stat", "score_iforest", "flag_iforest", "is_late"]


def date_dimension(fact, manifest):
    """Construit la dimension des jours de livraison.

    Entrée : fait (delivered_date au format AAAA-MM-JJ) ; manifeste des périodes.
    Sortie : DataFrame date, annee, trimestre, mois, annee_mois, periode ; un
    jour par ligne, sans trou, du premier jour de livraison du fait jusqu'au
    dernier jour de la période de test (ou plus tard si le fait va plus loin).
    Règle : le calendrier couvre d'avance les jours du lot de démonstration ;
    les lignes ajoutées en ligne par le subscriber trouvent donc leur jour dans
    la dimension sans reconstruire l'export. La période suit les coupures de
    02_split_periods.py ; elle n'est jamais dans le message.
    """
    cuts = manifest["coupures"]
    days = pd.to_datetime(fact["delivered_date"], format=DATE_FORMAT)
    last_day = max(days.max(), pd.Timestamp(manifest["periodes"]["test"]["dernier_jour"]))
    calendar = pd.date_range(days.min(), last_day, freq="D")
    labels = calendar.strftime(DATE_FORMAT)
    period = pd.Series("test", index=labels)
    period[labels <= cuts["fin_validation"]] = "validation"
    period[labels <= cuts["fin_apprentissage"]] = "apprentissage"
    return pd.DataFrame({
        "date": labels,
        "annee": calendar.year,
        "trimestre": calendar.quarter,
        "mois": calendar.month,
        "annee_mois": calendar.strftime("%Y-%m"),
        "periode": period.to_numpy(),
    })


def region_dimension(fact):
    """Construit la dimension des régions : une ligne par customer_state présent.

    Entrée : fait.
    Sortie : DataFrame à une colonne customer_state, triée.
    Règle : une commande sans région garde un champ vide dans le fait ; aucune
    région n'est inventée pour elle.
    """
    states = sorted(fact["customer_state"].dropna().unique())
    return pd.DataFrame({"customer_state": states})


def run_checks(gold, fact, dim_date, dim_region, comparison):
    """Contrôles bloquants des exports.

    Sortie : dictionnaire {nom du contrôle: True/False}.
    """
    evaluated = fact["evaluated"] == 1
    states = fact["customer_state"].dropna()
    return {
        "order_id_unique_dans_le_fait": bool(fact["order_id"].is_unique),
        "une_ligne_par_commande_gold": len(fact) == gold["order_id"].nunique(),
        "aucune_ligne_injectee": bool((gold["scenario"] == NATIVE).all()),
        "un_seul_run_id": fact["run_id"].nunique() == 1,
        "un_seul_modele": fact["model_name"].nunique() == 1,
        "cle_date_unique": bool(dim_date["date"].is_unique),
        "cle_region_unique": bool(dim_region["customer_state"].is_unique),
        "dates_du_fait_dans_la_dimension": bool(fact["delivered_date"].isin(dim_date["date"]).all()),
        "regions_du_fait_dans_la_dimension": bool(states.isin(dim_region["customer_state"]).all()),
        "decision_presente_si_evaluee": bool(fact.loc[evaluated, "decision"].notna().all()),
        "decision_vide_si_non_evaluee": bool(fact.loc[~evaluated, "decision"].isna().all()),
        "comparaison_meme_commandes": set(comparison["order_id"]) == set(fact["order_id"]),
    }


def write_csv(frame, path):
    """Écrit un CSV au format du projet (UTF-8, virgule, point décimal, vide = absent)."""
    frame.to_csv(path, index=False, encoding="utf-8", na_rep="", lineterminator="\n")
    LOGGER.info("Écrit : %s (%d lignes)", path, len(frame))


def main():
    """Point d'entrée : lecture de Gold, construction, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", help="Rejeu natif exporté (défaut : export.run_id)")
    parser.add_argument("--model", choices=MODEL_NAMES, help="Modèle exporté (défaut : detection.retained_model)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    run_id = args.run_id or config["export"]["run_id"]
    model_name = args.model or config["detection"]["retained_model"]
    if not run_id or not model_name:
        LOGGER.error("Rejeu ou modèle non fixé : renseigner export.run_id et detection.retained_model "
                     "(ou --run-id et --model).")
        return 1

    lake_root = config["resolved_paths"]["datalake"]
    gold_dir = lake_io.partition_dir(lake_root, "gold", NATIVE, run_id)
    gold = lake_io.read_partition(gold_dir)
    if gold.empty:
        LOGGER.error("Aucune donnée Gold dans %s", gold_dir)
        return 1
    LOGGER.info("Lecture de %s : %d lignes", gold_dir, len(gold))

    # Ordre stable : la reconstruction donne toujours le même fichier
    gold = gold.sort_values(["order_delivered_customer_date", "order_id"]).reset_index(drop=True)
    fact = gold_to_fact(gold, model_name)
    manifest_path = config["resolved_paths"]["models"] / "manifest_periodes.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dim_date = date_dimension(fact, manifest)
    dim_region = region_dimension(fact)
    comparison = gold[COMPARISON_COLUMNS]

    checks = run_checks(gold, fact, dim_date, dim_region, comparison)
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-36s %s", name, "OK" if passed else "ÉCHEC")
    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué : exports non écrits.")
        return 1

    export_dir = lake_root / "gold" / "export"
    export_dir.mkdir(parents=True, exist_ok=True)
    write_csv(fact[FACT_COLUMNS], export_dir / "fact_commandes.csv")
    write_csv(dim_date, export_dir / "dim_date_livraison.csv")
    write_csv(dim_region, export_dir / "dim_region.csv")
    write_csv(comparison, export_dir / "comparaison_methodes.csv")
    summary = {
        "run_id": run_id,
        "modele": model_name,
        "model_version": str(gold["model_version"].iloc[0]),
        "commandes": int(len(fact)),
        "commandes_evaluees": int((fact["evaluated"] == 1).sum()),
        "commandes_signalees": int((fact["decision"] == "signalee").sum()),
        "sans_region": int(fact["customer_state"].isna().sum()),
        "premier_jour_livre": fact["delivered_date"].min(),
        "dernier_jour_livre": fact["delivered_date"].max(),
        "calendrier_jusqu_au": dim_date["date"].iloc[-1],
        "controles": checks,
    }
    (export_dir / "export_resume.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Résumé : %s", {k: v for k, v in summary.items() if k != "controles"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
