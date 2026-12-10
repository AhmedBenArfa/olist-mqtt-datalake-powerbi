"""Reçoit les commandes depuis MQTT et alimente le Data Lake par lots.

Fonctionne sans intervention après lancement :
  - le callback `on_message` dépose seulement (charge utile, topic, qos, heure
    de réception) dans une file : aucun traitement lourd pendant la réception ;
  - toutes les `lake.batch_seconds` secondes, un lot est traité :
      1. Bronze : chaque message est ajouté tel que reçu (doublons compris) ;
      2. validation : un message illisible part dans bronze/rejets avec un motif ;
      3. Silver : typage, variables (common/features.py), statut de qualité
         (common/quality.py), une seule réception par event_id ;
      4. détection : scores des deux méthodes pour les commandes éligibles,
         décision score > seuil figé (common/detectors.py) ; score vide sinon ;
      5. Gold : un fichier Parquet par lot, avec l'heure de décision decided_at ;
      6. si scenario = natif, run_id = export.run_id et un modèle est retenu
         (detection.retained_model) : ajout des lignes à gold/export/fact_commandes.csv ;
  - Ctrl+C : arrêt propre, la file est vidée et le dernier lot écrit, puis un
    résumé est ajouté à results/subscriber_<run_id>.json.

Le subscriber ne lit jamais source/ ni work/ : il ne connaît que les messages reçus
et les fichiers de models/ (règle, modèle, seuils figés), chargés au démarrage.
La session MQTT est persistante (identifiant fixe, clean_session=False) : pendant
une coupure, le broker garde les messages QoS 1 qui lui sont destinés.

Lancement (le broker doit déjà tourner) :
    .\\env\\Scripts\\python.exe scripts\\07_subscriber.py --config config\\config.json
"""

import argparse
import json
import logging
import queue
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import lake_io  # noqa: E402
from common.config import load_config  # noqa: E402
from common.detectors import load_detectors, score_and_decide  # noqa: E402
from common.export import append_fact, gold_to_fact  # noqa: E402
from common.features import add_delivery_features  # noqa: E402
from common.quality import (  # noqa: E402
    MESSAGE_FIELDS,
    STATUS_OK,
    assess_quality,
    extract_partition,
    parse_message,
    records_to_frame,
)

LOGGER = logging.getLogger("subscriber")

SILVER_COLUMNS = MESSAGE_FIELDS + [
    "received_at",
    "delivery_days",
    "freight_ratio",
    "delivered_date",
    "estimated_date",
    "is_late",
    "late_days",
    "region_known",
    "quality_status",
    "quality_reason",
]
COUNTER_NAMES = [
    "recus",
    "rejetes",
    "doublons",
    "ecrits_silver",
    "eligibles",
    "non_eligibles",
    "evalues",
    "signales_stat",
    "signales_iforest",
    "ajoutes_export",
]


def make_client(config, inbox):
    """Crée le client MQTT et branche ses fonctions de rappel.

    Entrée : configuration, file où déposer les messages reçus.
    Sortie : client MQTT (pas encore connecté).
    Règle : identifiant fixe + clean_session=False = session persistante.
    """
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=config["mqtt"]["subscriber_client_id"],
        clean_session=False,
    )
    topic, qos = config["mqtt"]["topic"], config["mqtt"]["qos"]

    def on_connect(client, userdata, flags, reason_code, properties):
        """À chaque (re)connexion : s'abonner au topic du projet."""
        if reason_code.is_failure:
            LOGGER.error("Connexion refusée par le broker : %s", reason_code)
            return
        LOGGER.info("Connecté (session déjà présente sur le broker : %s) ; abonnement à %s en QoS %s",
                    flags.session_present, topic, qos)
        client.subscribe(topic, qos=qos)

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        """Signale une déconnexion ; Paho se reconnecte seul si elle est inattendue."""
        if reason_code.is_failure:
            LOGGER.warning("Déconnexion inattendue du broker (%s) ; reconnexion automatique", reason_code)
        else:
            LOGGER.info("Déconnecté du broker (%s)", reason_code)

    def on_message(client, userdata, message):
        """Dépose le message dans la file, avec l'heure de réception UTC."""
        inbox.put((message.payload, message.topic, message.qos, datetime.now(timezone.utc)))

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client


class RunState:
    """Mémoire du subscriber pour un rejeu : event_id déjà vus et compteurs."""

    def __init__(self, lake_root, scenario, run_id):
        """Recharge les event_id déjà présents dans Silver (reprise après arrêt)."""
        self.scenario = scenario
        self.run_id = run_id
        self.silver_dir = lake_io.partition_dir(lake_root, "silver", scenario, run_id)
        self.gold_dir = lake_io.partition_dir(lake_root, "gold", scenario, run_id)
        self.seen = lake_io.read_event_ids(self.silver_dir)
        self.counters = dict.fromkeys(COUNTER_NAMES, 0)
        if self.seen:
            LOGGER.info("Reprise : %d event_id déjà présents dans Silver pour %s/%s",
                        len(self.seen), scenario, run_id)


def get_state(states, lake_root, scenario, run_id):
    """Renvoie la mémoire d'un rejeu, en la créant à la première rencontre."""
    key = (scenario, run_id)
    if key not in states:
        states[key] = RunState(lake_root, scenario, run_id)
    return states[key]


def drain(inbox):
    """Vide la file de réception et renvoie tous les messages en attente."""
    messages = []
    while True:
        try:
            messages.append(inbox.get_nowait())
        except queue.Empty:
            return messages


def export_target(config):
    """Indique quel rejeu alimente l'export Power BI, et avec quel modèle.

    Entrée : configuration.
    Sortie : (run_id exporté, modèle retenu, chemin de fact_commandes.csv) ;
    run_id ou modèle à None si la décision n'est pas encore prise.
    """
    path = config["resolved_paths"]["datalake"] / "gold" / "export" / "fact_commandes.csv"
    return config["export"]["run_id"], config["detection"]["retained_model"], path


def write_gold(silver, state, detectors, export, batch_number):
    """Note un lot Silver, écrit Gold et, si besoin, alimente l'export Power BI.

    Entrée : lignes Silver nouvelles d'un rejeu, mémoire du rejeu, détecteurs,
    cible d'export, numéro du lot.
    Sortie : compteurs (évalués, signalés par méthode, ajoutés à l'export).
    Règle : seul le scénario natif du run_id retenu, avec un modèle retenu,
    alimente fact_commandes.csv ; jamais une ligne injectée.
    """
    gold = score_and_decide(silver, detectors, datetime.now(timezone.utc))
    lake_io.write_part(state.gold_dir, gold, batch_number)
    counts = {
        "evalues": int(gold["evaluated"].sum()),
        "signales_stat": int(gold["flag_stat"].sum()),
        "signales_iforest": int(gold["flag_iforest"].sum()),
        "ajoutes_export": 0,
    }
    export_run_id, model_name, export_path = export
    if state.scenario == "natif" and state.run_id == export_run_id and model_name:
        counts["ajoutes_export"] = append_fact(export_path, gold_to_fact(gold, model_name))
    return counts


def process_batch(messages, states, lake_root, batch_number, detectors, export):
    """Traite un lot : Bronze, rejets, Silver, détection, Gold.

    Entrée : messages reçus depuis le dernier lot, mémoire des rejeux, racine du
    Data Lake, numéro du lot, détecteurs chargés, cible d'export.
    Sortie : compteurs du lot (dictionnaire).
    Règle : Bronze reçoit tout ; Silver et Gold ne reçoivent qu'une réception par
    event_id ; un message rejeté n'arrête pas le traitement des autres.
    """
    batch = dict.fromkeys(COUNTER_NAMES, 0)
    bronze_rows, reject_rows, new_records = {}, {}, {}

    for raw, topic, qos, received_at in messages:
        scenario, run_id = extract_partition(raw, lake_io.UNKNOWN)
        state = get_state(states, lake_root, scenario, run_id)
        state.counters["recus"] += 1
        batch["recus"] += 1
        bronze_row = {
            "received_at": received_at.isoformat(),
            "topic": topic,
            "qos": qos,
            # Texte reçu tel quel ; un octet non UTF-8 est noté \xNN au lieu d'être perdu
            "raw": raw.decode("utf-8", errors="backslashreplace"),
        }
        bronze_rows.setdefault((scenario, run_id), []).append(bronze_row)

        record, reason = parse_message(raw)
        if reason:
            reject_rows.setdefault(run_id, []).append({**bronze_row, "reason": reason})
            state.counters["rejetes"] += 1
            batch["rejetes"] += 1
            continue
        if record["event_id"] in state.seen:
            state.counters["doublons"] += 1
            batch["doublons"] += 1
            continue
        state.seen.add(record["event_id"])
        record["received_at"] = received_at
        new_records.setdefault((scenario, run_id), []).append(record)

    for (scenario, run_id), rows in bronze_rows.items():
        lake_io.append_jsonl(lake_io.bronze_events_path(lake_root, scenario, run_id), rows)
    for run_id, rows in reject_rows.items():
        lake_io.append_jsonl(lake_io.rejects_path(lake_root, run_id), rows)

    for (scenario, run_id), records in new_records.items():
        silver = assess_quality(add_delivery_features(records_to_frame(records)))[SILVER_COLUMNS]
        state = states[(scenario, run_id)]
        lake_io.write_part(state.silver_dir, silver, batch_number)
        eligible = int((silver["quality_status"] == STATUS_OK).sum())
        counts = {"ecrits_silver": len(silver), "eligibles": eligible, "non_eligibles": len(silver) - eligible}
        counts.update(write_gold(silver, state, detectors, export, batch_number))
        for name, value in counts.items():
            state.counters[name] += value
            batch[name] += value
    return batch


def write_summaries(states, results_dir, session_start):
    """Ajoute le bilan de cette session au fichier de chaque rejeu rencontré.

    Règle : un subscriber peut être arrêté puis relancé (test de coupure) ;
    chaque session est ajoutée à la liste `sessions`, rien n'est écrasé.
    """
    results_dir.mkdir(parents=True, exist_ok=True)
    for (scenario, run_id), state in states.items():
        path = results_dir / f"subscriber_{run_id}.json"
        content = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"sessions": []}
        content["sessions"].append({
            "scenario": scenario,
            "debut_utc": session_start.isoformat(),
            "fin_utc": datetime.now(timezone.utc).isoformat(),
            **state.counters,
            "event_id_distincts_en_silver": len(state.seen),
        })
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        LOGGER.info("Bilan %s/%s ajouté à %s", scenario, run_id, path)


def main():
    """Point d'entrée : connexion, boucle des lots, arrêt propre sur Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--duration", type=float,
                        help="Arrêt propre automatique après N secondes (tests) ; sans option : Ctrl+C")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    lake_root = config["resolved_paths"]["datalake"]
    batch_seconds = config["lake"]["batch_seconds"]
    # Modèles et seuils figés chargés une fois : refus de démarrer s'ils manquent ou ont changé
    detectors = load_detectors(config["resolved_paths"]["models"])
    LOGGER.info("Détecteurs chargés : version %s, seuils %s", detectors["thresholds"]["model_version"],
                detectors["thresholds"]["seuils"])
    export = export_target(config)
    if export[0] and export[1]:
        LOGGER.info("Export Power BI en ligne : run_id %s, modèle %s -> %s", *export)
    else:
        LOGGER.info("Export Power BI en ligne désactivé (export.run_id ou detection.retained_model non fixé) ; "
                    "Gold reste complet et 08_export_gold.py reconstruira l'export")
    inbox = queue.Queue()
    states = {}
    session_start = datetime.now(timezone.utc)

    client = make_client(config, inbox)
    LOGGER.info("Connexion au broker %s:%s", config["mqtt"]["host"], config["mqtt"]["port"])
    client.connect(config["mqtt"]["host"], config["mqtt"]["port"], keepalive=60)
    client.loop_start()
    LOGGER.info("En attente de messages ; écriture par lots toutes les %s s ; Ctrl+C pour arrêter", batch_seconds)

    batch_number = 0
    next_batch = time.monotonic() + batch_seconds
    stop_at = time.monotonic() + args.duration if args.duration else None
    try:
        while stop_at is None or time.monotonic() < stop_at:
            time.sleep(max(0.0, min(0.5, next_batch - time.monotonic())))
            if time.monotonic() < next_batch:
                continue
            next_batch += batch_seconds
            messages = drain(inbox)
            if messages:
                batch_number += 1
                counts = process_batch(messages, states, lake_root, batch_number, detectors, export)
                LOGGER.info("Lot %d : %s", batch_number,
                            ", ".join(f"{name} {value}" for name, value in counts.items()))
        LOGGER.info("Durée demandée écoulée : arrêt propre")
    except KeyboardInterrupt:
        LOGGER.info("Arrêt demandé : vidage de la file et du dernier lot")
    finally:
        client.disconnect()
        client.loop_stop()
        messages = drain(inbox)
        if messages:
            batch_number += 1
            counts = process_batch(messages, states, lake_root, batch_number, detectors, export)
            LOGGER.info("Dernier lot %d : %s", batch_number,
                        ", ".join(f"{name} {value}" for name, value in counts.items()))
        write_summaries(states, config["resolved_paths"]["results"], session_start)
    return 0


if __name__ == "__main__":
    sys.exit(main())
