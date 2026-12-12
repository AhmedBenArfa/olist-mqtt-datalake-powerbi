"""Vérifie qu'un poste peut faire tourner le projet et adapte le rapport Power BI.

Appelé par `installer.bat` après la création de l'environnement Python ; peut aussi
être lancé seul :
    .\\env\\Scripts\\python.exe scripts\\outils\\preparer_poste.py --config config\\config.json

Ce qu'il fait, dans l'ordre :
1. vérifie que les bibliothèques du projet s'importent ;
2. remplace le paramètre Power BI `DossierProjet` par le dossier où se trouve le projet
   (seul endroit du rapport qui dépend du disque) ;
3. vérifie la présence des CSV sources, des modèles figés et des exports Gold ;
4. remet si besoin les fins de ligne Windows des modèles JSON (cas d'un téléchargement
   sans conversion), puis vérifie que les modèles se chargent et que leurs empreintes
   correspondent aux seuils figés (un modèle différent rendrait les seuils sans objet).

Ne modifie aucune donnée. Code de sortie 1 si une pièce indispensable manque.
"""

import argparse
import hashlib
import importlib
import json
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.config import load_config  # noqa: E402

LOGGER = logging.getLogger("preparer_poste")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXPRESSIONS = (PROJECT_ROOT / "powerbi" / "LivraisonsAtypiques.SemanticModel" / "definition"
               / "expressions.tmdl")
# Module importé : nom du paquet tel qu'installé par requirements.txt
LIBRARIES = {"pandas": "pandas", "numpy": "numpy", "paho.mqtt": "paho-mqtt",
             "pyarrow": "pyarrow", "sklearn": "scikit-learn", "joblib": "joblib",
             "openpyxl": "openpyxl"}
MODELS = ["stat_rule.json", "iforest.joblib", "features.json", "thresholds.json",
          "manifest_periodes.json"]
EXPORTS = ["fact_commandes.csv", "dim_date_livraison.csv", "dim_region.csv",
           "comparaison_methodes.csv"]


def check_libraries():
    """Importe chaque bibliothèque du projet.

    Sortie : liste des paquets qui ne s'importent pas (vide si tout va bien).
    """
    missing = []
    for module, package in LIBRARIES.items():
        try:
            imported = importlib.import_module(module)
            LOGGER.info("  OK  %-12s %s", package, getattr(imported, "__version__", ""))
        except ImportError as error:
            LOGGER.error("  ABSENT  %s (%s)", package, error)
            missing.append(package)
    return missing


def set_powerbi_folder(project_root):
    """Écrit le dossier du projet dans le paramètre Power BI `DossierProjet`.

    Entrée : dossier racine du projet sur ce poste.
    Sortie : True si le paramètre est à jour (modifié ou déjà juste), False sinon.
    Règle : Power BI Desktop doit être fermé, sinon il réécrirait l'ancienne valeur
    en enregistrant.
    """
    if not EXPRESSIONS.is_file():
        LOGGER.error("Fichier du modèle Power BI introuvable : %s", EXPRESSIONS)
        return False
    text = EXPRESSIONS.read_text(encoding="utf-8")
    pattern = re.compile(r'(expression DossierProjet = ")([^"]*)(")')
    match = pattern.search(text)
    if not match:
        LOGGER.error("Paramètre DossierProjet introuvable dans %s", EXPRESSIONS)
        return False
    folder = str(project_root)
    if match.group(2) == folder:
        LOGGER.info("Power BI : DossierProjet déjà égal à %s", folder)
        return True
    EXPRESSIONS.write_text(pattern.sub(lambda m: m.group(1) + folder + m.group(3), text, count=1),
                           encoding="utf-8")
    LOGGER.info("Power BI : DossierProjet %s -> %s", match.group(2), folder)
    return True


def missing_files(directory, names, label):
    """Liste les fichiers attendus absents d'un dossier et les journalise.

    Entrée : dossier, noms de fichiers attendus, libellé pour le journal.
    Sortie : liste des chemins absents.
    """
    absent = [directory / name for name in names if not (directory / name).is_file()]
    if absent:
        for path in absent:
            LOGGER.warning("  ABSENT  %s : %s", label, path)
    else:
        LOGGER.info("  OK  %s (%d fichiers) dans %s", label, len(names), directory)
    return absent


def restore_line_endings(models_dir):
    """Remet en fins de ligne Windows les modèles texte dont seule la fin de ligne diffère.

    Entrée : dossier models/.
    Sortie : liste des fichiers réécrits.
    Règle : les empreintes des seuils figés ont été calculées sur des fichiers JSON en
    fins de ligne Windows (CRLF). Un téléchargement ou un clone sans conversion les livre
    en fins de ligne Unix (LF) : même contenu, autre empreinte, et le subscriber refuse
    alors de démarrer. Un fichier n'est réécrit que si sa version CRLF redonne
    exactement l'empreinte figée ; le contenu des modèles n'est jamais modifié.
    """
    from common import detectors
    thresholds_path = models_dir / "thresholds.json"
    if not thresholds_path.is_file():
        return []
    frozen = json.loads(thresholds_path.read_text(encoding="utf-8"))["empreintes_modeles"]
    rewritten = []
    for name in ("stat_rule.json", "features.json"):
        path = models_dir / name
        if not path.is_file() or detectors.file_sha256(path) == frozen.get(name):
            continue
        crlf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if hashlib.sha256(crlf).hexdigest() == frozen.get(name):
            path.write_bytes(crlf)
            rewritten.append(name)
            LOGGER.info("  Fins de ligne remises en CRLF : %s (contenu identique)", name)
    return rewritten


def check_models(models_dir):
    """Charge les deux méthodes et vérifie leurs empreintes contre les seuils figés.

    Sortie : True si les détecteurs se chargent comme dans le subscriber.
    """
    from common import detectors  # import tardif : nécessite pandas et scikit-learn
    try:
        loaded = detectors.load_detectors(models_dir)
    except (OSError, ValueError, RuntimeError) as error:
        LOGGER.error("  Modèles non chargés : %s", error)
        return False
    LOGGER.info("  OK  modèles chargés, version %s, empreintes conformes",
                loaded["thresholds"]["model_version"])
    return True


def main():
    """Enchaîne les vérifications et affiche ce qu'il reste à faire."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    LOGGER.info("\n[1] Bibliothèques Python")
    if check_libraries():
        LOGGER.error("Bibliothèques manquantes : relancer installer.bat")
        return 1

    config = load_config(args.config)
    paths = config["resolved_paths"]

    LOGGER.info("\n[2] Rapport Power BI")
    folder_ok = set_powerbi_folder(PROJECT_ROOT)

    LOGGER.info("\n[3] Fichiers du projet")
    sources = missing_files(paths["source"], list(config["source_files"].values()), "CSV sources")
    models = missing_files(paths["models"], MODELS, "modèles figés")
    exports = missing_files(paths["datalake"] / "gold" / "export", EXPORTS, "exports Power BI")
    exports += missing_files(paths["quality"], ["hors_rejeu.csv"], "contrôle qualité")

    LOGGER.info("\n[4] Détecteurs")
    if not models:
        restore_line_endings(paths["models"])
    models_ok = not models and check_models(paths["models"])

    LOGGER.info("\n--- Bilan ---")
    if sources:
        LOGGER.warning("CSV sources absents : les déposer dans %s (Kaggle, « Brazilian "
                       "E-Commerce Public Dataset by Olist »). Indispensables seulement pour "
                       "reconstruire depuis le début (scripts 01 à 05).", paths["source"])
    if models:
        LOGGER.warning("Modèles absents : copier le dossier models/ du projet d'origine "
                       "(ne pas réentraîner : les seuils sont figés).")
    if exports:
        LOGGER.warning("Exports absents : copier datalake/ et quality/ du projet d'origine, ou "
                       "rejouer la chaîne (README, ordre de lancement) puis 08_export_gold.py.")
    ready = folder_ok and models_ok and not exports
    if ready:
        LOGGER.info("Poste prêt : ouvrir powerbi\\LivraisonsAtypiques.pbip puis Actualiser ; "
                    "pour le direct, voir docs\\guide_demonstration.md.")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
