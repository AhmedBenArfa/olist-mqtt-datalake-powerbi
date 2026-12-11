"""Mesure le débit et la latence d'un rejeu, et fait le bilan des messages.

Latence d'une commande = decided_at − published_at : deux horodatages UTC pris
sur la même machine (publication par le publisher, décision par le subscriber).
Jamais à partir d'une date historique de livraison.

Débit = commandes décidées par seconde entre la première publication et la
dernière décision du rejeu.

À lancer après l'arrêt propre du subscriber (file et dernier lot vidés).

Entrées : Gold et Bronze du rejeu, results/publisher_<run_id>.json, results/subscriber_<run_id>.json
Sortie  : results/mesures_pipeline.json (une entrée par rejeu mesuré)

Lancement :
    .\\env\\Scripts\\python.exe scripts\\11_measure_pipeline.py --config config\\config.json --run-id <run_id> --scenario natif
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
from common.quality import SCENARIOS  # noqa: E402

LOGGER = logging.getLogger("measure_pipeline")

PUBLISHER_KEYS = ["commandes_emises", "doublons_emis", "invalides_emis", "messages_confirmes_par_le_broker"]


def read_json(path):
    """Lit un fichier JSON s'il existe, sinon renvoie None."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def latency_and_throughput(gold):
    """Calcule la latence par commande et le débit du rejeu.

    Entrée : DataFrame Gold du rejeu (published_at, decided_at en UTC).
    Sortie : dictionnaire (médiane, 95e percentile, maximum en secondes ; débit).
    """
    published = pd.to_datetime(gold["published_at"], utc=True)
    decided = pd.to_datetime(gold["decided_at"], utc=True)
    latency = (decided - published).dt.total_seconds()
    span = (decided.max() - published.min()).total_seconds()
    return {
        "commandes_decidees": int(len(gold)),
        "latence_secondes": {
            "mediane": round(float(latency.median()), 3),
            "percentile_95": round(float(latency.quantile(0.95)), 3),
            "maximum": round(float(latency.max()), 3),
            "minimum": round(float(latency.min()), 3),
        },
        "premiere_publication_utc": published.min().isoformat(),
        "derniere_decision_utc": decided.max().isoformat(),
        "duree_secondes": round(span, 3),
        "debit_commandes_par_seconde": round(len(gold) / span, 2) if span > 0 else None,
        "latence_negative": int((latency < 0).sum()),
    }


def message_balance(publisher, subscriber, scenario, bronze_lines, gold_rows):
    """Bilan émis / reçus / rejetés / doublons / conservés.

    Entrée : résumés du publisher et du subscriber, scénario mesuré, lignes
    Bronze, lignes Gold. Seuls les lots et sessions de ce scénario sont comptés.
    Sortie : dictionnaire du bilan, avec l'écart éventuel (pertes) explicité.
    Règle : messages émis = commandes + doublons + invalides ; pour ce rejeu,
    Bronze doit compter toutes les réceptions rangées sous son run_id.
    """
    lots = [lot for lot in (publisher["lots"] if publisher else []) if lot["scenario"] == scenario]
    sessions = [s for s in (subscriber["sessions"] if subscriber else []) if s["scenario"] == scenario]
    emitted = {key: sum(lot.get(key, 0) for lot in lots) for key in PUBLISHER_KEYS}
    received = {name: sum(s.get(name, 0) for s in sessions) for name in ["recus", "rejetes", "doublons", "ecrits_silver", "evalues"]}
    emitted_total = emitted["commandes_emises"] + emitted["doublons_emis"] + emitted["invalides_emis"]
    return {
        "lots_publies": len(lots),
        "sessions_subscriber": len(sessions),
        **emitted,
        "messages_emis": emitted_total,
        "recus_sous_ce_run_id": received["recus"],
        "rejetes": received["rejetes"],
        "doublons_ecartes": received["doublons"],
        "conserves_silver": received["ecrits_silver"],
        "evalues": received["evalues"],
        "lignes_bronze": bronze_lines,
        "lignes_gold": gold_rows,
        "commandes_emises_moins_conservees": emitted["commandes_emises"] - received["ecrits_silver"],
    }


def main():
    """Point d'entrée : lecture du rejeu, mesures, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", required=True, help="Rejeu mesuré")
    parser.add_argument("--scenario", choices=SCENARIOS, default="natif", help="Scénario du rejeu")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    lake_root, results_dir = config["resolved_paths"]["datalake"], config["resolved_paths"]["results"]
    gold = lake_io.read_partition(lake_io.partition_dir(lake_root, "gold", args.scenario, args.run_id))
    if gold.empty:
        LOGGER.error("Aucune ligne Gold pour %s/%s", args.scenario, args.run_id)
        return 1
    bronze_path = lake_io.bronze_events_path(lake_root, args.scenario, args.run_id)
    with bronze_path.open(encoding="utf-8") as handle:
        bronze_lines = sum(1 for _ in handle)

    measures = latency_and_throughput(gold)
    balance = message_balance(read_json(results_dir / f"publisher_{args.run_id}.json"),
                              read_json(results_dir / f"subscriber_{args.run_id}.json"),
                              args.scenario, bronze_lines, len(gold))
    entry = {"scenario": args.scenario, "run_id": args.run_id, **measures, "bilan": balance}

    output_path = results_dir / "mesures_pipeline.json"
    content = read_json(output_path) or {"rejeux": {}}
    content["rejeux"][args.run_id] = entry
    output_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")

    LOGGER.info("Latence (s) : %s ; débit : %s commandes/s sur %.1f s", measures["latence_secondes"],
                measures["debit_commandes_par_seconde"], measures["duree_secondes"])
    LOGGER.info("Bilan : %s", balance)
    LOGGER.info("Écrit : %s", output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
