"""Découpe la table commande en trois périodes chronologiques.

Les commandes sont triées par date de livraison client puis par order_id. Deux
jours de coupure sont choisis pour approcher les parts de la configuration
(60 % apprentissage, 20 % validation, 20 % test). La coupure se fait sur le jour
calendaire : toutes les commandes livrées le même jour sont dans la même période.

Entrée  : work/orders_prepared.parquet
Sorties : work/orders_split.parquet (colonne `periode` ajoutée),
          models/manifest_periodes.json (effectifs, bornes, coupures, parts réelles)

Lancement :
    .\\env\\Scripts\\python.exe scripts\\02_split_periods.py --config config\\config.json
"""

import argparse
import json
import logging
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.features import calendar_day  # noqa: E402

LOGGER = logging.getLogger("split_periods")

PERIODS = ["apprentissage", "validation", "test"]
DAY_FORMAT = "%Y-%m-%d"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def choose_cut_days(day_counts, total, target_shares):
    """Choisit les derniers jours de chaque période avant la dernière.

    Entrée : effectifs par jour (Series triée, index = jour), total des commandes,
    parts cumulées visées (ex. [0.6, 0.8]).
    Sortie : liste des jours de coupure ; la période k s'arrête à la fin du jour k.
    Règle : pour chaque part visée, on prend le jour dont la part cumulée
    (commandes livrées jusqu'à ce jour inclus) est la plus proche de la cible.
    En cas d'égalité, le jour le plus ancien l'emporte (choix déterministe).
    """
    cumulative_share = day_counts.cumsum() / total
    cut_days = []
    for target in target_shares:
        distance = (cumulative_share - target).abs()
        cut_days.append(distance.idxmin())
    return cut_days


def assign_period(delivered_day, cut_days):
    """Attribue une période à chaque commande selon son jour de livraison.

    Entrée : Series des jours de livraison, liste des deux jours de coupure.
    Sortie : Series de libellés `apprentissage`, `validation` ou `test`.
    """
    first_cut, second_cut = cut_days
    period = pd.Series("test", index=delivered_day.index, dtype="str")
    period[delivered_day <= second_cut] = "validation"
    period[delivered_day <= first_cut] = "apprentissage"
    return period


def build_manifest(split, delivered_day, cut_days, config):
    """Résume chaque période : effectif, part, premières et dernières dates.

    Entrée : table découpée, jours de livraison, jours de coupure, configuration.
    Sortie : dictionnaire prêt à écrire en JSON.
    """
    total = len(split)
    periods = {}
    for name in PERIODS:
        mask = split["periode"] == name
        dates = split.loc[mask, "order_delivered_customer_date"]
        days = delivered_day[mask]
        periods[name] = {
            "effectif": int(mask.sum()),
            "part_reelle": round(mask.sum() / total, 4),
            "part_visee": config["split"][{"apprentissage": "train", "validation": "validation", "test": "test"}[name]],
            "premier_jour": days.min().strftime(DAY_FORMAT),
            "dernier_jour": days.max().strftime(DAY_FORMAT),
            "premiere_livraison": dates.min().strftime(TIME_FORMAT),
            "derniere_livraison": dates.max().strftime(TIME_FORMAT),
            "jours_distincts": int(days.nunique()),
        }
    return {
        "source": "work/orders_prepared.parquet",
        "regle": "tri par order_delivered_customer_date puis order_id ; coupure sur le jour calendaire de livraison",
        "total": total,
        "coupures": {
            "fin_apprentissage": cut_days[0].strftime(DAY_FORMAT),
            "fin_validation": cut_days[1].strftime(DAY_FORMAT),
        },
        "periodes": periods,
    }


def run_checks(split, delivered_day, manifest):
    """Contrôle le découpage.

    Entrée : table découpée, jours de livraison, manifeste.
    Sortie : dictionnaire {nom du contrôle: True/False}.
    """
    periods_per_day = split.groupby(delivered_day)["periode"].nunique()
    bounds = [manifest["periodes"][name] for name in PERIODS]
    increasing = all(
        bounds[k]["dernier_jour"] < bounds[k + 1]["premier_jour"] for k in range(len(bounds) - 1)
    )
    return {
        "aucun_jour_dans_deux_periodes": bool((periods_per_day == 1).all()),
        "bornes_strictement_croissantes": increasing,
        "somme_effectifs_egale_total": sum(b["effectif"] for b in bounds) == manifest["total"],
        "aucune_periode_vide": all(b["effectif"] > 0 for b in bounds),
        "order_id_unique": bool(split["order_id"].is_unique),
        "aucune_date_livraison_absente": bool(split["order_delivered_customer_date"].notna().all()),
    }


def main():
    """Point d'entrée : lecture, tri, coupures, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    shares = [config["split"]["train"], config["split"]["validation"], config["split"]["test"]]
    if not math.isclose(sum(shares), 1.0):
        LOGGER.error("Les parts split.* doivent faire 1 au total (actuellement %s)", sum(shares))
        return 1

    input_path = config["resolved_paths"]["work"] / "orders_prepared.parquet"
    LOGGER.info("Lecture de %s", input_path)
    orders = pd.read_parquet(input_path)

    split = orders.sort_values(["order_delivered_customer_date", "order_id"]).reset_index(drop=True)
    delivered_day = calendar_day(split["order_delivered_customer_date"])
    day_counts = delivered_day.value_counts().sort_index()
    targets = [shares[0], shares[0] + shares[1]]
    cut_days = choose_cut_days(day_counts, len(split), targets)
    split["periode"] = assign_period(delivered_day, cut_days)

    manifest = build_manifest(split, delivered_day, cut_days, config)
    checks = run_checks(split, delivered_day, manifest)
    manifest["controles"] = checks

    for name in PERIODS:
        period = manifest["periodes"][name]
        LOGGER.info("%-13s %6d commandes (%.2f %%) du %s au %s", name, period["effectif"],
                    100 * period["part_reelle"], period["premier_jour"], period["dernier_jour"])
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-36s %s", name, "OK" if passed else "ÉCHEC")

    output_path = config["resolved_paths"]["work"] / "orders_split.parquet"
    split.to_parquet(output_path, index=False)
    LOGGER.info("Écrit : %s (%d lignes)", output_path, len(split))
    manifest_path = config["resolved_paths"]["models"] / "manifest_periodes.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", manifest_path)

    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
