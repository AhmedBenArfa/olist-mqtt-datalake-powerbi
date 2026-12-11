"""Évalue les deux méthodes sur la période de test, avec des seuils déjà figés.

Aucune étiquette d'anomalie n'existe : pas de précision, de rappel ni de F1.
Les indicateurs sont :
  - part des altérations signalées (scénario injecté), par type et par méthode ;
  - taux de signalement natif = signalées / évaluées (test natif) ;
  - accord des deux méthodes (les deux, une seule, aucune) sur le test natif ;
  - croisement alerte × retard observé (descriptif : le retard n'est pas une étiquette) ;
  - examen de cas : 10 commandes au score le plus élevé et 10 tirées au hasard
    (graine), avec une colonne `classement` laissée vide pour l'examen manuel.

Ce script ne modifie ni les modèles ni les seuils : il lit Gold et la référence
des injections, et écrit dans results/.

Entrées : Gold natif (run_id exporté), Gold injecté, reference/injections_reference.parquet,
          models/manifest_periodes.json, models/thresholds.json
Sorties : results/evaluation.json, results/evaluation_alterations.csv,
          results/evaluation_croisement_retard.csv, results/cas_examines.csv

Lancement :
    .\\env\\Scripts\\python.exe scripts\\10_evaluate.py --config config\\config.json --run-id natif_v1 --run-id-injecte injecte_v1 --model iforest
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
from common.detectors import METHODS  # noqa: E402

LOGGER = logging.getLogger("evaluate")

CASE_COUNT = 10
CASE_COLUMNS = [
    "groupe",
    "order_id",
    "score",
    "decision",
    "delivery_days",
    "customer_state",
    "items_price_sum",
    "freight_sum",
    "freight_ratio",
    "n_items",
    "is_late",
    "late_days",
    "classement",
]


def test_rows(gold, cuts):
    """Garde les commandes livrées pendant la période de test.

    Entrée : DataFrame Gold ; coupures du manifeste des périodes.
    Sortie : lignes dont le jour de livraison est postérieur à la fin de la validation.
    """
    end_validation = pd.Timestamp(cuts["fin_validation"])
    return gold[gold["delivered_date"] > end_validation]


def native_indicators(test):
    """Taux de signalement, accord et effectifs sur le test natif.

    Entrée : lignes Gold natives de la période de test.
    Sortie : dictionnaire d'indicateurs.
    Règle : le dénominateur du taux est le nombre de commandes ÉVALUÉES.
    """
    evaluated = test[test["evaluated"] == 1]
    stat, iforest = evaluated["flag_stat"] == 1, evaluated["flag_iforest"] == 1
    return {
        "commandes": int(len(test)),
        "evaluees": int(len(evaluated)),
        "non_evaluees": int(len(test) - len(evaluated)),
        "premier_jour": test["delivered_date"].min().strftime("%Y-%m-%d"),
        "dernier_jour": test["delivered_date"].max().strftime("%Y-%m-%d"),
        "signalees": {m: int((evaluated[f"flag_{m}"] == 1).sum()) for m in METHODS},
        "taux_signalement": {m: round(float((evaluated[f"flag_{m}"] == 1).mean()), 6) for m in METHODS},
        "accord": {
            "deux_methodes": int((stat & iforest).sum()),
            "regle_statistique_seule": int((stat & ~iforest).sum()),
            "isolation_forest_seul": int((~stat & iforest).sum()),
            "aucune": int((~stat & ~iforest).sum()),
        },
    }


def late_crossing(test):
    """Croise la décision de chaque méthode avec le retard observé.

    Entrée : lignes Gold natives de test.
    Sortie : DataFrame methode, decision, retard, commandes, part_des_decisions.
    Règle : descriptif uniquement ; les commandes sans date promise forment
    leur propre catégorie de retard (« inconnu »).
    """
    evaluated = test[test["evaluated"] == 1]
    late = evaluated["is_late"].map({1: "en_retard", 0: "a_l_heure"}).fillna("inconnu")
    rows = []
    for method in METHODS:
        decision = evaluated[f"flag_{method}"].map({1: "signalee", 0: "non_signalee"})
        table = pd.crosstab(decision, late)
        for dec in table.index:
            total = int(table.loc[dec].sum())
            for status in table.columns:
                count = int(table.loc[dec, status])
                rows.append({"methode": method, "decision": dec, "retard": status, "commandes": count,
                             "part_des_decisions": round(count / total, 6)})
    return pd.DataFrame(rows)


def alteration_indicators(injected, reference):
    """Part des altérations signalées, par type et par méthode.

    Entrée : Gold du rejeu injecté ; référence des injections.
    Sortie : (DataFrame par type et méthode, dictionnaire de synthèse).
    Règle : dénominateur = commandes altérées reçues et évaluées ; la part
    signalée parmi les commandes NON altérées du même rejeu sert de point de
    comparaison (elle devrait rester proche du taux natif).
    """
    merged = injected.merge(reference[["order_id", "alteration_type"]], on="order_id", how="left",
                            validate="one_to_one")
    evaluated = merged[merged["evaluated"] == 1]
    altered = evaluated[evaluated["alteration_type"].notna()]
    untouched = evaluated[evaluated["alteration_type"].isna()]
    rows = []
    for kind, group in altered.groupby("alteration_type"):
        for method in METHODS:
            rows.append({
                "alteration_type": kind,
                "methode": method,
                "alterees_evaluees": int(len(group)),
                "signalees": int((group[f"flag_{method}"] == 1).sum()),
                "part_signalee": round(float((group[f"flag_{method}"] == 1).mean()), 6),
                "score_median": round(float(group[f"score_{method}"].median()), 6),
            })
    summary = {
        "commandes_recues": int(len(injected)),
        "alterees_dans_la_reference": int(len(reference)),
        "alterees_recues_et_evaluees": int(len(altered)),
        "part_signalee_toutes_alterations": {m: round(float((altered[f"flag_{m}"] == 1).mean()), 6) for m in METHODS},
        "part_signalee_non_alterees": {m: round(float((untouched[f"flag_{m}"] == 1).mean()), 6) for m in METHODS},
    }
    return pd.DataFrame(rows), summary


def examined_cases(test, model_name, seed):
    """Sélectionne les cas à examiner à la main pour le modèle retenu.

    Entrée : lignes Gold natives de test ; modèle (`stat` ou `iforest`) ; graine.
    Sortie : DataFrame de 20 lignes (10 scores les plus élevés, 10 tirées au
    hasard parmi les autres commandes évaluées) avec `classement` vide.
    Règle : le classement (justifiable / suspect / incertain) est fait par
    l'équipe, pas par le script.
    """
    evaluated = test[test["evaluated"] == 1].copy()
    evaluated["score"] = evaluated[f"score_{model_name}"]
    evaluated["decision"] = evaluated[f"flag_{model_name}"].map({1: "signalee", 0: "non_signalee"})
    top = evaluated.sort_values(["score", "order_id"], ascending=[False, True]).head(CASE_COUNT)
    rest = evaluated[~evaluated["order_id"].isin(top["order_id"])].sort_values("order_id")
    random_rows = rest.sample(n=CASE_COUNT, random_state=seed)
    cases = pd.concat([top.assign(groupe="score_le_plus_eleve"), random_rows.assign(groupe="tire_au_hasard")])
    cases["classement"] = ""
    # Fichier lu à la main : arrondi à l'affichage seulement, après la sélection
    cases = cases.round({"score": 4, "delivery_days": 2, "items_price_sum": 2, "freight_sum": 2, "freight_ratio": 3})
    return cases[CASE_COLUMNS]


def write_csv(frame, path):
    """Écrit un CSV au format du projet."""
    frame.to_csv(path, index=False, encoding="utf-8", na_rep="", lineterminator="\n")
    LOGGER.info("Écrit : %s (%d lignes)", path, len(frame))


def main():
    """Point d'entrée : lecture de Gold et de la référence, indicateurs, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", help="Rejeu natif évalué (défaut : export.run_id)")
    parser.add_argument("--run-id-injecte", required=True, help="Rejeu du scénario injecté")
    parser.add_argument("--model", choices=METHODS,
                        help="Modèle des cas examinés (défaut : detection.retained_model ; sans modèle, pas de cas)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    run_id = args.run_id or config["export"]["run_id"]
    model_name = args.model or config["detection"]["retained_model"]
    if not run_id:
        LOGGER.error("Rejeu natif non fixé : export.run_id ou --run-id")
        return 1
    lake_root, models_dir = config["resolved_paths"]["datalake"], config["resolved_paths"]["models"]
    cuts = json.loads((models_dir / "manifest_periodes.json").read_text(encoding="utf-8"))["coupures"]
    thresholds = json.loads((models_dir / "thresholds.json").read_text(encoding="utf-8"))

    native = lake_io.read_partition(lake_io.partition_dir(lake_root, "gold", "natif", run_id))
    injected = lake_io.read_partition(lake_io.partition_dir(lake_root, "gold", "injecte", args.run_id_injecte))
    reference = pd.read_parquet(config["resolved_paths"]["reference"] / "injections_reference.parquet")
    if native.empty or injected.empty:
        LOGGER.error("Gold vide pour %s (natif) ou %s (injecté)", run_id, args.run_id_injecte)
        return 1
    native_test = test_rows(native, cuts)
    LOGGER.info("Natif %s : %d commandes en Gold, dont %d en période de test", run_id, len(native), len(native_test))

    native_summary = native_indicators(native_test)
    alterations, alteration_summary = alteration_indicators(injected, reference)
    crossing = late_crossing(native_test)

    results_dir = config["resolved_paths"]["results"]
    results_dir.mkdir(parents=True, exist_ok=True)
    evaluation = {
        "run_id_natif": run_id,
        "run_id_injecte": args.run_id_injecte,
        "model_version": thresholds["model_version"],
        "seuils": thresholds["seuils"],
        "date_calibration_utc": thresholds["date_calibration_utc"],
        "periode_test_debut_apres": cuts["fin_validation"],
        "test_natif": native_summary,
        "scenario_injecte": alteration_summary,
        "alterations_par_type": alterations.to_dict(orient="records"),
        "remarque": "aucune etiquette d'anomalie : pas de precision, de rappel ni de F1",
    }
    (results_dir / "evaluation.json").write_text(json.dumps(evaluation, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", results_dir / "evaluation.json")
    write_csv(alterations, results_dir / "evaluation_alterations.csv")
    write_csv(crossing, results_dir / "evaluation_croisement_retard.csv")
    if model_name:
        write_csv(examined_cases(native_test, model_name, config["seed"]), results_dir / "cas_examines.csv")
    else:
        LOGGER.info("Aucun modèle retenu : cas_examines.csv sera produit après le choix du modèle (--model)")

    LOGGER.info("Test natif : %s", {k: native_summary[k] for k in ["evaluees", "signalees", "taux_signalement", "accord"]})
    LOGGER.info("Altérations signalées : %s", alteration_summary["part_signalee_toutes_alterations"])
    for row in alterations.itertuples():
        LOGGER.info("  %-19s %-8s %3d / %3d (%.1f %%)", row.alteration_type, row.methode, row.signalees,
                    row.alterees_evaluees, 100 * row.part_signalee)
    return 0


if __name__ == "__main__":
    sys.exit(main())
