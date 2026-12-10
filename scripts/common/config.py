"""Lecture et validation du fichier de configuration JSON du projet."""

import json
from pathlib import Path

# Racine du projet : deux niveaux au-dessus de scripts/common/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Clés obligatoires, par section, pour que tous les scripts trouvent leurs paramètres
REQUIRED_KEYS = {
    "paths": ["source", "work", "datalake", "models", "quality", "reference", "results", "samples"],
    "source_files": ["orders", "order_items", "customers"],
    "mqtt": ["host", "port", "topic", "qos", "subscriber_client_id"],
    "replay": ["rate_per_second"],
    "lake": ["batch_seconds"],
    "split": ["train", "validation", "test"],
    "detection": ["alert_budget", "min_region_count", "iforest", "model_version", "retained_model"],
    "export": ["run_id"],
    "injection": ["share", "freight_factor", "delay_days"],
}


def load_config(config_path):
    """Lit le fichier de configuration et vérifie qu'il est complet.

    Entrée : chemin du fichier JSON (absolu ou relatif au dossier courant).
    Sortie : dictionnaire de configuration, avec une clé supplémentaire
    `resolved_paths` qui donne chaque dossier de `paths` en chemin absolu.
    Règle : aucun paramètre n'est codé en dur dans les scripts ; une clé
    manquante arrête le script avec un message explicite.
    """
    config_path = Path(config_path)
    if not config_path.is_file():
        raise FileNotFoundError(
            f"Configuration introuvable : {config_path}. "
            "Copier config/config.example.json en config/config.json."
        )
    with config_path.open(encoding="utf-8") as handle:
        config = json.load(handle)

    missing = []
    for section, keys in REQUIRED_KEYS.items():
        if section not in config:
            missing.append(section)
            continue
        missing.extend(f"{section}.{key}" for key in keys if key not in config[section])
    if "seed" not in config:
        missing.append("seed")
    if missing:
        raise KeyError(f"Clés absentes de la configuration : {', '.join(missing)}")

    # Les chemins relatifs sont lus depuis la racine du projet, quel que soit
    # le dossier d'où le script est lancé.
    config["resolved_paths"] = {
        name: (PROJECT_ROOT / value).resolve() for name, value in config["paths"].items()
    }
    return config


def source_file(config, name):
    """Renvoie le chemin absolu d'un des trois CSV sources.

    Entrée : configuration chargée, nom logique (`orders`, `order_items`, `customers`).
    Sortie : objet Path vers le fichier dans le dossier `source`.
    """
    return config["resolved_paths"]["source"] / config["source_files"][name]
