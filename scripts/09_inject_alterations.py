"""Prépare le scénario de test artificiel : une copie altérée de la période de test.

Environ `injection.share` (1 %) des commandes éligibles de test sont tirées au
hasard (graine de la configuration). Exactement la moitié reçoit un fret
multiplié par `injection.freight_factor` (5), l'autre moitié une date de
livraison décalée de `injection.delay_days` (15) jours (point ouvert 7, décision
du 2026-12-11 : moitié-moitié).

La copie publiée ne contient AUCUNE colonne signalant l'injection : le modèle et
le subscriber ne peuvent pas savoir quelles commandes sont altérées. La liste des
altérations vit uniquement dans reference/.

Entrée  : work/orders_split.parquet (seules les lignes `test` sont lues)
Sorties : work/orders_test_injecte.parquet (copie altérée, à publier en scénario injecte),
          reference/injections_reference.parquet (commandes altérées, valeurs avant / après)

Lancement :
    .\\env\\Scripts\\python.exe scripts\\09_inject_alterations.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.features import add_delivery_features  # noqa: E402
from common.quality import STATUS_OK, assess_quality  # noqa: E402

LOGGER = logging.getLogger("inject_alterations")

TEST_PERIOD = "test"
FREIGHT, DELAY = "fret_multiplie", "livraison_retardee"
TRACKED = ["freight_sum", "order_delivered_customer_date", "delivery_days", "freight_ratio", "is_late", "late_days"]


def draw_alterations(eligible_ids, share, seed):
    """Tire les commandes à altérer et leur type d'altération.

    Entrée : order_id des commandes éligibles de test (triés), part visée, graine.
    Sortie : DataFrame order_id, alteration_type (moitié fret, moitié retard).
    Règle : tirage sans remise avec un générateur NumPy initialisé par la graine ;
    les identifiants sont triés avant le tirage pour que le résultat ne dépende
    pas de l'ordre de lecture. Si le nombre tiré est impair, le fret reçoit la
    commande en plus.
    """
    rng = np.random.default_rng(seed)
    count = int(round(share * len(eligible_ids)))
    chosen = rng.choice(np.asarray(eligible_ids), size=count, replace=False)
    freight_count = (count + 1) // 2
    types = [FREIGHT] * freight_count + [DELAY] * (count - freight_count)
    return pd.DataFrame({"order_id": chosen, "alteration_type": types})


def apply_alterations(test_orders, draws, freight_factor, delay_days):
    """Applique les altérations à une copie de la période de test.

    Entrée : commandes de test (colonnes de la table commande), tirage,
    multiplicateur du fret, décalage en jours.
    Sortie : copie altérée, mêmes colonnes, triée par nouvelle date de livraison
    puis order_id (ordre du rejeu).
    Règle : seule la colonne visée change ; durée, ratio et retard seront
    recalculés par le subscriber à partir des champs du message.
    """
    altered = test_orders.copy()
    freight_ids = draws.loc[draws["alteration_type"] == FREIGHT, "order_id"]
    delay_ids = draws.loc[draws["alteration_type"] == DELAY, "order_id"]
    freight_mask = altered["order_id"].isin(freight_ids)
    delay_mask = altered["order_id"].isin(delay_ids)
    altered.loc[freight_mask, "freight_sum"] = altered.loc[freight_mask, "freight_sum"] * freight_factor
    altered.loc[delay_mask, "order_delivered_customer_date"] = (
        altered.loc[delay_mask, "order_delivered_customer_date"] + pd.Timedelta(days=delay_days)
    )
    return altered.sort_values(["order_delivered_customer_date", "order_id"]).reset_index(drop=True)


def build_reference(original, altered, draws, seed, freight_factor, delay_days):
    """Construit la référence des injections : valeurs avant et après altération.

    Entrée : commandes de test d'origine et altérées, tirage, paramètres.
    Sortie : DataFrame, une ligne par commande altérée.
    Règle : durée, ratio et retard sont recalculés avec common/features.py,
    comme le fera le subscriber.
    """
    before = add_delivery_features(original).set_index("order_id").loc[draws["order_id"], TRACKED]
    after = add_delivery_features(altered).set_index("order_id").loc[draws["order_id"], TRACKED]
    reference = draws.set_index("order_id")
    for column in TRACKED:
        reference[f"{column}_origine"] = before[column]
        reference[f"{column}_altere"] = after[column]
    reference["graine"] = seed
    reference["freight_factor"] = freight_factor
    reference["delay_days"] = delay_days
    return reference.reset_index()


def run_checks(test_orders, altered, draws, reference, expected_count):
    """Contrôles bloquants de l'injection.

    Sortie : dictionnaire {nom du contrôle: True/False}.
    """
    original = test_orders.set_index("order_id").sort_index()
    changed = altered.set_index("order_id").sort_index()
    untouched = ~original.index.isin(draws["order_id"])
    freight_ids = draws.loc[draws["alteration_type"] == FREIGHT, "order_id"]
    delay_ids = draws.loc[draws["alteration_type"] == DELAY, "order_id"]
    other_than_freight = [c for c in original.columns if c != "freight_sum"]
    other_than_date = [c for c in original.columns if c != "order_delivered_customer_date"]
    checks = {
        "uniquement_periode_test": (test_orders["periode"] == TEST_PERIOD).all(),
        "nombre_attendu": len(draws) == expected_count,
        "moitie_moitie": abs((draws["alteration_type"] == FREIGHT).sum() - (draws["alteration_type"] == DELAY).sum()) <= 1,
        "commandes_distinctes": bool(draws["order_id"].is_unique),
        "memes_commandes_et_colonnes": original.index.equals(changed.index) and list(original.columns) == list(changed.columns),
        "commandes_non_tirees_identiques": original[untouched].equals(changed[untouched]),
        "fret_seul_change": original.loc[freight_ids, other_than_freight].equals(changed.loc[freight_ids, other_than_freight]),
        "date_seule_change": original.loc[delay_ids, other_than_date].equals(changed.loc[delay_ids, other_than_date]),
        "aucune_colonne_injection_dans_la_copie": not any("alter" in c or "inject" in c for c in altered.columns),
        "reference_complete": len(reference) == len(draws),
    }
    return {name: bool(passed) for name, passed in checks.items()}


def main():
    """Point d'entrée : lecture du test, tirage, altération, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    settings, seed = config["injection"], config["seed"]

    input_path = config["resolved_paths"]["work"] / "orders_split.parquet"
    LOGGER.info("Lecture de %s (période %s uniquement)", input_path, TEST_PERIOD)
    orders = pd.read_parquet(input_path)
    test_orders = orders[orders["periode"] == TEST_PERIOD].reset_index(drop=True)
    quality = assess_quality(add_delivery_features(test_orders))
    eligible_ids = sorted(quality.loc[quality["quality_status"] == STATUS_OK, "order_id"])
    LOGGER.info("Test : %d commandes, dont %d éligibles", len(test_orders), len(eligible_ids))

    draws = draw_alterations(eligible_ids, settings["share"], seed)
    altered = apply_alterations(test_orders, draws, settings["freight_factor"], settings["delay_days"])
    reference = build_reference(test_orders, altered, draws, seed, settings["freight_factor"], settings["delay_days"])
    expected = int(round(settings["share"] * len(eligible_ids)))
    checks = run_checks(test_orders, altered, draws, reference, expected)

    LOGGER.info("Altérations : %s", draws["alteration_type"].value_counts().to_dict())
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-40s %s", name, "OK" if passed else "ÉCHEC")
    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué : rien n'est écrit.")
        return 1

    copy_path = config["resolved_paths"]["work"] / "orders_test_injecte.parquet"
    altered.to_parquet(copy_path, index=False)
    LOGGER.info("Écrit : %s (%d commandes)", copy_path, len(altered))
    reference_dir = config["resolved_paths"]["reference"]
    reference_dir.mkdir(parents=True, exist_ok=True)
    reference_path = reference_dir / "injections_reference.parquet"
    reference.to_parquet(reference_path, index=False)
    LOGGER.info("Écrit : %s (%d altérations)", reference_path, len(reference))
    summary = {
        "graine": seed,
        "part": settings["share"],
        "commandes_test": int(len(test_orders)),
        "commandes_test_eligibles": len(eligible_ids),
        "alterations": {kind: int(n) for kind, n in draws["alteration_type"].value_counts().sort_index().items()},
        "controles": checks,
    }
    (reference_dir / "injections_resume.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                           encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
