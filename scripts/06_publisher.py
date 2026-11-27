"""Rejoue les commandes livrées dans MQTT, une commande complète par message.

Le publisher simule le système qui annonce la fin d'une livraison. Il lit la
table commande déjà agrégée, la trie par date de livraison client puis par
order_id, et publie chaque commande sur le topic du projet, en QoS 1, à la
cadence demandée. Il ne publie que les champs du contrat de message (aucune
colonne interne comme `periode`, aucun indicateur d'injection).

Lancement (le broker et le subscriber doivent déjà tourner) :
    .\\env\\Scripts\\python.exe scripts\\06_publisher.py --config config\\config.json --scenario natif --run-id natif_v1

Options de test : --duplicate-every N (republie un message sur N à l'identique),
--send-invalid (envoie trois messages invalides au début du rejeu).
"""

import argparse
import json
import logging
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.features import calendar_day  # noqa: E402
from common.quality import (  # noqa: E402
    MESSAGE_FIELDS,
    RUN_ID_PATTERN,
    SCENARIOS,
    SOURCE_TIMESTAMP_FIELDS,
    SOURCE_TIMESTAMP_FORMAT,
    make_event_id,
)

LOGGER = logging.getLogger("publisher")
PUBLISH_TIMEOUT_SECONDS = 60
PROGRESS_EVERY = 5_000


def parse_args():
    """Lit les arguments de la ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--run-id", required=True, help="Identifiant du rejeu (lettres, chiffres, - et _)")
    parser.add_argument("--input", help="Table à rejouer (défaut : work/orders_split.parquet)")
    parser.add_argument("--from-date", help="Premier jour de livraison rejoué, AAAA-MM-JJ (inclus)")
    parser.add_argument("--to-date", help="Dernier jour de livraison rejoué, AAAA-MM-JJ (inclus)")
    parser.add_argument("--limit", type=int, help="Nombre maximal de commandes publiées")
    parser.add_argument("--rate", type=float, help="Messages par seconde (défaut : replay.rate_per_second)")
    parser.add_argument("--duplicate-every", type=int, help="Republier un message sur N (test de doublon)")
    parser.add_argument("--send-invalid", action="store_true", help="Envoyer 3 messages invalides (test de rejet)")
    return parser.parse_args()


def select_orders(table, from_date, to_date, limit):
    """Trie et filtre les commandes à rejouer.

    Entrée : table commande, bornes de jours (texte ou None), limite (ou None).
    Sortie : DataFrame trié par date de livraison client puis order_id.
    Règle : l'ordre du rejeu est l'ordre réel des livraisons.
    """
    ordered = table.sort_values(["order_delivered_customer_date", "order_id"])
    day = calendar_day(ordered["order_delivered_customer_date"])
    if from_date:
        ordered = ordered[day >= pd.Timestamp(from_date)]
        day = day[ordered.index]
    if to_date:
        ordered = ordered[day <= pd.Timestamp(to_date)]
    if limit is not None:
        ordered = ordered.head(limit)
    return ordered.reset_index(drop=True)


def _json_value(value):
    """Convertit une valeur pandas en valeur JSON (vide -> null)."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.strftime(SOURCE_TIMESTAMP_FORMAT)
    if hasattr(value, "item"):
        return value.item()
    return value


def build_message(row, run_id, scenario):
    """Construit le message d'une commande selon le contrat.

    Entrée : ligne de la table commande, run_id, scénario.
    Sortie : dictionnaire avec exactement les champs MESSAGE_FIELDS.
    Règle : published_at = heure réelle d'émission en UTC, distincte de la
    date historique de livraison.
    """
    message = {
        "event_id": make_event_id(run_id, row["order_id"]),
        "run_id": run_id,
        "scenario": scenario,
        "order_id": row["order_id"],
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    for field in SOURCE_TIMESTAMP_FIELDS + ["customer_state", "items_price_sum", "freight_sum", "n_items"]:
        message[field] = _json_value(row[field])
    return {field: message[field] for field in MESSAGE_FIELDS}


def invalid_messages(run_id, scenario):
    """Trois messages volontairement invalides pour tester les rejets.

    Sortie : liste de (description, charge utile en bytes).
    """
    return [
        ("texte non JSON", b"ceci n'est pas un message JSON"),
        ("order_id absent", json.dumps({"event_id": f"{run_id}:test_invalide", "run_id": run_id,
                                        "scenario": scenario}).encode("utf-8")),
        ("montant en texte", json.dumps({"event_id": f"{run_id}:test_type", "run_id": run_id,
                                         "scenario": scenario, "order_id": "test_type",
                                         "items_price_sum": "cent euros"}).encode("utf-8")),
    ]


def connect(config, run_id):
    """Ouvre la connexion au broker et démarre la boucle réseau de Paho.

    Entrée : configuration, run_id (sert à nommer le client).
    Sortie : client MQTT connecté.
    """
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"publisher-{run_id}")
    host, port = config["mqtt"]["host"], config["mqtt"]["port"]
    LOGGER.info("Connexion au broker %s:%s", host, port)
    client.connect(host, port, keepalive=60)
    client.loop_start()
    return client


def append_summary(path, summary):
    """Ajoute le résumé de cette exécution au fichier du rejeu.

    Règle : un même run_id peut être publié en plusieurs lots (lot de démo) ;
    chaque exécution est ajoutée à la liste `lots`, rien n'est écrasé.
    """
    content = {"lots": []}
    if path.is_file():
        content = json.loads(path.read_text(encoding="utf-8"))
    content["lots"].append(summary)
    content["total_commandes_emises"] = sum(lot["commandes_emises"] for lot in content["lots"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    """Point d'entrée : sélection, connexion, publication cadencée, résumé."""
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    if not RUN_ID_PATTERN.match(args.run_id):
        LOGGER.error("run_id invalide : lettres, chiffres, - et _ uniquement (64 caractères au plus)")
        return 1
    rate = args.rate if args.rate is not None else config["replay"]["rate_per_second"]
    if rate <= 0:
        LOGGER.error("La cadence doit être strictement positive")
        return 1

    input_path = Path(args.input) if args.input else config["resolved_paths"]["work"] / "orders_split.parquet"
    LOGGER.info("Lecture de %s", input_path)
    orders = select_orders(pd.read_parquet(input_path), args.from_date, args.to_date, args.limit)
    if orders.empty:
        LOGGER.error("Aucune commande à publier avec ces filtres")
        return 1
    LOGGER.info("%d commandes à publier, scénario %s, run_id %s, %.1f messages/s",
                len(orders), args.scenario, args.run_id, rate)

    topic, qos = config["mqtt"]["topic"], config["mqtt"]["qos"]
    client = connect(config, args.run_id)
    pending = []
    duplicates = invalid = 0
    started_at = datetime.now(timezone.utc)
    clock_start = time.monotonic()

    if args.send_invalid:
        for description, payload in invalid_messages(args.run_id, args.scenario):
            pending.append(client.publish(topic, payload, qos=qos))
            invalid += 1
            LOGGER.info("Message invalide envoyé : %s", description)

    for position, row in enumerate(orders.to_dict("records")):
        # Cadence : la commande n° k part au plus tôt k / rate secondes après le début
        wait = clock_start + position / rate - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        payload = json.dumps(build_message(row, args.run_id, args.scenario), ensure_ascii=False).encode("utf-8")
        pending.append(client.publish(topic, payload, qos=qos))
        if args.duplicate_every and (position + 1) % args.duplicate_every == 0:
            # Doublon de transport : exactement le même message, même event_id
            pending.append(client.publish(topic, payload, qos=qos))
            duplicates += 1
        if (position + 1) % PROGRESS_EVERY == 0:
            LOGGER.info("%d commandes publiées", position + 1)

    LOGGER.info("Attente de la confirmation du broker pour %d messages", len(pending))
    for info in pending:
        info.wait_for_publish(timeout=PUBLISH_TIMEOUT_SECONDS)
    confirmed = sum(info.is_published() for info in pending)
    client.disconnect()
    client.loop_stop()
    duration = time.monotonic() - clock_start

    summary = {
        "run_id": args.run_id,
        "scenario": args.scenario,
        "entree": str(input_path),
        "filtres": {"from_date": args.from_date, "to_date": args.to_date, "limit": args.limit},
        "cadence_demandee": rate,
        "commandes_emises": int(len(orders)),
        "doublons_emis": duplicates,
        "invalides_emis": invalid,
        "messages_emis": int(len(orders)) + duplicates + invalid,
        "messages_confirmes_par_le_broker": int(confirmed),
        "premiere_livraison_historique": orders["order_delivered_customer_date"].min().strftime(SOURCE_TIMESTAMP_FORMAT),
        "derniere_livraison_historique": orders["order_delivered_customer_date"].max().strftime(SOURCE_TIMESTAMP_FORMAT),
        "debut_utc": started_at.isoformat(),
        "fin_utc": datetime.now(timezone.utc).isoformat(),
        "duree_secondes": round(duration, 3),
        "cadence_observee": round(len(pending) / duration, 1) if duration > 0 else None,
    }
    summary_path = config["resolved_paths"]["results"] / f"publisher_{args.run_id}.json"
    append_summary(summary_path, summary)
    LOGGER.info("Émis : %d commandes, %d doublons, %d invalides ; confirmés : %d/%d en %.1f s",
                summary["commandes_emises"], duplicates, invalid, confirmed, len(pending), duration)
    LOGGER.info("Résumé ajouté à %s", summary_path)
    return 0 if confirmed == len(pending) else 1


if __name__ == "__main__":
    sys.exit(main())
