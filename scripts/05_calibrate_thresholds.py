"""Fixe le seuil d'alerte de chaque méthode sur la période de validation, puis le fige.

Pour chaque méthode, le seuil est choisi pour qu'environ `detection.alert_budget`
(2 %) des commandes éligibles de validation soient signalées. Décision appliquée
ensuite partout : commande signalée si score > seuil.

Gel des seuils : le fichier écrit contient l'empreinte des trois fichiers de
modèles. Relancer le script avec la même `detection.model_version` ne réécrit
rien ; si les seuils obtenus diffèrent, le script s'arrête en erreur. Toute
recalibration exige une nouvelle `detection.model_version` (décision explicite).

Entrée  : work/orders_split.parquet (seules les lignes `validation` sont lues),
          models/stat_rule.json, models/iforest.joblib, models/features.json
Sortie  : models/thresholds.json

Lancement :
    .\\env\\Scripts\\python.exe scripts\\05_calibrate_thresholds.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import load_config  # noqa: E402
from common.detectors import (  # noqa: E402
    METHODS,
    load_iforest,
    load_stat_rule,
    model_fingerprints,
    score_both,
)
from common.features import add_delivery_features  # noqa: E402
from common.quality import STATUS_OK, assess_quality  # noqa: E402

LOGGER = logging.getLogger("calibrate_thresholds")

VALIDATION_PERIOD = "validation"
DECISION_RULE = "commande signalee si score > seuil (inegalite stricte)"


def load_validation_orders(path):
    """Lit les commandes de validation et leur applique les règles de Silver.

    Entrée : chemin de work/orders_split.parquet.
    Sortie : DataFrame des commandes de validation avec variables et statut.
    Règle : ni l'apprentissage ni le test ne servent au réglage du seuil.
    """
    orders = pd.read_parquet(path)
    validation = orders[orders["periode"] == VALIDATION_PERIOD]
    return assess_quality(add_delivery_features(validation))


def threshold_for_budget(scores, budget):
    """Seuil tel qu'environ `budget` des scores lui soient strictement supérieurs.

    Entrée : Series des scores des commandes éligibles de validation, part visée.
    Sortie : seuil (réel).
    Règle : quantile (1 − budget) des scores, avec interpolation linéaire entre
    deux scores voisins ; la part réellement signalée est mesurée et enregistrée.
    """
    return float(np.quantile(scores.to_numpy(), 1 - budget))


def agreement(flags):
    """Compte les commandes signalées par les deux méthodes, une seule, aucune.

    Entrée : DataFrame des décisions (colonnes flag_stat, flag_iforest, booléens).
    Sortie : dictionnaire d'effectifs.
    """
    stat, iforest = flags["flag_stat"], flags["flag_iforest"]
    return {
        "deux_methodes": int((stat & iforest).sum()),
        "regle_statistique_seule": int((stat & ~iforest).sum()),
        "isolation_forest_seul": int((~stat & iforest).sum()),
        "aucune": int((~stat & ~iforest).sum()),
    }


def calibrate(eligible, rule, model, spec, budget):
    """Calcule le seuil, la part signalée et l'accord des méthodes sur la validation.

    Entrée : commandes éligibles de validation, détecteurs, part visée.
    Sortie : (seuils par méthode, parts signalées, effectifs signalés, accord).
    """
    scores = score_both(eligible, rule, model, spec)
    thresholds, shares, counts, flags = {}, {}, {}, pd.DataFrame(index=eligible.index)
    for method in METHODS:
        score = scores[f"score_{method}"]
        thresholds[method] = threshold_for_budget(score, budget)
        flags[f"flag_{method}"] = score > thresholds[method]
        counts[method] = int(flags[f"flag_{method}"].sum())
        shares[method] = round(counts[method] / len(eligible), 6)
    return thresholds, shares, counts, agreement(flags), scores


def frozen_status(path, content):
    """Compare le calcul du jour aux seuils déjà figés.

    Entrée : chemin de thresholds.json, contenu qui serait écrit.
    Sortie : "absent" (aucun gel), "identique" (même version, mêmes seuils et
    modèles), "autre_version" (recalibration demandée), "conflit" (même version
    mais seuils ou modèles différents : interdit).
    """
    if not path.is_file():
        return "absent"
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if frozen["model_version"] != content["model_version"]:
        return "autre_version"
    same = (frozen["seuils"] == content["seuils"]
            and frozen["empreintes_modeles"] == content["empreintes_modeles"])
    return "identique" if same else "conflit"


def main():
    """Point d'entrée : lecture de la validation, seuils, contrôles, gel."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    budget = config["detection"]["alert_budget"]
    model_version = config["detection"]["model_version"]
    if not 0 < budget < 1:
        LOGGER.error("detection.alert_budget doit être entre 0 et 1 (actuellement %s)", budget)
        return 1

    models_dir = config["resolved_paths"]["models"]
    rule = load_stat_rule(models_dir / "stat_rule.json")
    model, spec = load_iforest(models_dir / "iforest.joblib", models_dir / "features.json")

    input_path = config["resolved_paths"]["work"] / "orders_split.parquet"
    LOGGER.info("Lecture de %s (période %s uniquement)", input_path, VALIDATION_PERIOD)
    validation = load_validation_orders(input_path)
    eligible = validation[validation["quality_status"] == STATUS_OK]
    LOGGER.info("Validation : %d commandes, dont %d éligibles", len(validation), len(eligible))

    thresholds, shares, counts, agree, scores = calibrate(eligible, rule, model, spec, budget)
    checks = {
        "uniquement_validation": bool((validation["periode"] == VALIDATION_PERIOD).all()),
        "scores_presents_pour_chaque_eligible": bool(scores.notna().all().all()),
        "part_signalee_proche_du_budget": all(abs(shares[m] - budget) <= 0.001 for m in METHODS),
        "accord_coherent": sum(agree.values()) == len(eligible),
    }

    content = {
        "model_version": model_version,
        "date_calibration_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "periode": VALIDATION_PERIOD,
        "budget_alertes": budget,
        "regle_de_decision": DECISION_RULE,
        "seuils": thresholds,
        "commandes_validation_eligibles": int(len(eligible)),
        "commandes_signalees_validation": counts,
        "part_signalee_validation": shares,
        "accord_methodes_validation": agree,
        "graine": config["seed"],
        "empreintes_modeles": model_fingerprints(models_dir),
        "controles": checks,
    }

    for method in METHODS:
        LOGGER.info("Seuil %-8s %.6f : %d commandes signalées sur %d (%.2f %%)", method, thresholds[method],
                    counts[method], len(eligible), 100 * shares[method])
    LOGGER.info("Accord sur la validation : %s", agree)
    for name, passed in checks.items():
        LOGGER.info("Contrôle %-38s %s", name, "OK" if passed else "ÉCHEC")
    if not all(checks.values()):
        LOGGER.error("Au moins un contrôle a échoué : seuils non écrits.")
        return 1

    output_path = models_dir / "thresholds.json"
    status = frozen_status(output_path, content)
    if status == "identique":
        LOGGER.info("Seuils déjà figés pour %s et identiques : %s n'est pas réécrit.", model_version, output_path)
        return 0
    if status == "conflit":
        LOGGER.error("Seuils figés pour %s différents du calcul actuel. Pour recalibrer, changer "
                     "detection.model_version (décision explicite) ; %s n'est pas modifié.",
                     model_version, output_path)
        return 1
    output_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s (seuils figés, version %s)", output_path, model_version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
