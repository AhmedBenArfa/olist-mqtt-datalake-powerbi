"""Affiche de façon lisible le contenu d'une couche du Data Lake pour un rejeu.

Sert à vérifier la collecte et, pendant la démonstration, à suivre une même
commande de Bronze à Silver puis à Gold. Lecture seule : ne modifie rien.

Exemples :
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche bronze --run-id essai_1
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche silver --run-id essai_1 --order-id 36989eb07a0de2d3d3129eea35553875
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche rejets --run-id essai_doublon
"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import lake_io  # noqa: E402
from common.config import load_config  # noqa: E402


def show_jsonl(path, order_id, count):
    """Affiche des lignes Bronze ou de rejets, avec le message reçu mis en forme.

    Entrée : fichier JSONL, order_id recherché (ou None), nombre de lignes à montrer.
    Sortie : aucune (affichage) ; le texte `raw` est décodé s'il s'agit de JSON.
    """
    if not path.is_file():
        print(f"Fichier absent : {path}")
        return
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    print(f"{path}\n{len(lines)} ligne(s) au total")
    if order_id:
        lines = [line for line in lines if f'"order_id": "{order_id}"' in line["raw"]]
        print(f"{len(lines)} réception(s) pour la commande {order_id}")
    for number, line in enumerate(lines[:count], start=1):
        print(f"\n--- Réception {number}")
        for key in ("received_at", "topic", "qos", "reason"):
            if key in line:
                print(f"{key:12s}: {line[key]}")
        print("raw (message tel que reçu) :")
        try:
            print(json.dumps(json.loads(line["raw"]), indent=2, ensure_ascii=False))
        except json.JSONDecodeError:
            print(f"  {line['raw']}")


def show_parquet(directory, order_id, count):
    """Affiche des lignes Silver ou Gold, une colonne par ligne d'écran.

    Entrée : dossier de la partition, order_id recherché (ou None), nombre de lignes.
    """
    table = lake_io.read_partition(directory)
    if table.empty:
        print(f"Aucune donnée dans : {directory}")
        return
    print(f"{directory}\n{len(table)} ligne(s), {table['event_id'].nunique()} event_id distinct(s)")
    if "quality_status" in table:
        print("Statuts de qualité :", table["quality_status"].value_counts().to_dict())
    if order_id:
        table = table[table["order_id"] == order_id]
        print(f"{len(table)} ligne(s) pour la commande {order_id}")
    with pd.option_context("display.max_colwidth", 80):
        for number, (_, row) in enumerate(table.head(count).iterrows(), start=1):
            print(f"\n--- Ligne {number}")
            print(row.to_string())


def main():
    """Point d'entrée : choisit le fichier de la couche demandée et l'affiche."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--couche", required=True, choices=["bronze", "rejets", "silver", "gold"])
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--scenario", default="natif", choices=["natif", "injecte", lake_io.UNKNOWN])
    parser.add_argument("--order-id", help="Ne montrer que cette commande")
    parser.add_argument("-n", type=int, default=1, help="Nombre de lignes à afficher (défaut 1)")
    args = parser.parse_args()
    lake_root = load_config(args.config)["resolved_paths"]["datalake"]

    if args.couche == "bronze":
        show_jsonl(lake_io.bronze_events_path(lake_root, args.scenario, args.run_id), args.order_id, args.n)
    elif args.couche == "rejets":
        show_jsonl(lake_io.rejects_path(lake_root, args.run_id), args.order_id, args.n)
    else:
        show_parquet(lake_io.partition_dir(lake_root, args.couche, args.scenario, args.run_id),
                     args.order_id, args.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
