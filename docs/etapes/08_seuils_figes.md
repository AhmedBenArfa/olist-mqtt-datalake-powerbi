# Étape 8 — Calibration et gel des seuils

*Projet « Livraisons et commandes atypiques » · 2026-12-10*

## Objectif

Transformer chaque score en **décision** : une commande est **signalée** si son score dépasse
un seuil. Le seuil de chaque méthode est choisi sur la période de **validation**, puis
**figé** avant toute utilisation du test.

```
work/orders_split.parquet  (période validation, commandes éligibles)
models/stat_rule.json, iforest.joblib, features.json
        |
        v
05_calibrate_thresholds.py  ------>  models/thresholds.json  (seuils figés, version v1)
```

| Élément | Contenu |
| --- | --- |
| **Entrée** | `work/orders_split.parquet`, lignes de la période `validation` uniquement ; les trois fichiers de modèles |
| **Sortie** | `models/thresholds.json` |
| **Décision** | Commande signalée si **score > seuil** (inégalité stricte) |

## 1. Pourquoi un budget d'alertes plutôt qu'un seuil « naturel »

La base ne contient aucune étiquette « anomalie » : on ne peut pas choisir le seuil qui
détecterait « les vraies anomalies ». On raisonne donc en **charge d'examen** : l'équipe qui
analyse les commandes peut en examiner environ **2 %** (`detection.alert_budget`). Le seuil de
chaque méthode est la valeur au-dessus de laquelle se trouvent 2 % des commandes de
validation.

Ce 2 % est une **capacité de traitement**, pas une estimation du taux réel d'anomalies.

## 2. Pourquoi la validation, et pas l'apprentissage ni le test

| Période | Rôle dans la détection |
| --- | --- |
| Apprentissage | Références de la règle et entraînement d'Isolation Forest |
| **Validation** | **Réglage du seuil** : des commandes que les modèles n'ont jamais vues, comme en production |
| Test | Bilan final uniquement, avec des seuils déjà figés |

Régler le seuil sur l'apprentissage donnerait une image trop optimiste (les modèles
connaissent déjà ces commandes). Le régler sur le test reviendrait à ajuster le résultat
qu'on prétend ensuite mesurer.

## 3. Le calcul

Pour chaque méthode : seuil = **quantile 98 %** des scores des commandes éligibles de
validation (interpolation linéaire entre deux scores voisins). La part réellement signalée
est ensuite mesurée avec la règle `score > seuil` et enregistrée.

## 4. Le gel des seuils

Un seuil n'a de sens qu'avec le modèle sur lequel il a été calibré. `thresholds.json` contient
donc l'**empreinte SHA-256** des trois fichiers de modèles et une **version** (`v1`, clé
`detection.model_version` de la configuration).

| Situation à la relance du script 05 | Comportement |
| --- | --- |
| Aucun seuil figé | Écrit `thresholds.json` |
| Même version, mêmes seuils et mêmes modèles | Ne réécrit rien (la date de calibration d'origine est conservée) |
| Même version, mais seuils ou modèles différents | **Arrêt en erreur**, fichier non modifié |
| Nouvelle version dans la configuration | Recalibration (décision explicite) |

Au démarrage, le subscriber recalcule les empreintes des modèles : si un fichier a changé
depuis le gel, il **refuse de démarrer**.

## 5. Le code

| Fichier | Fonction | Rôle |
| --- | --- | --- |
| `05_calibrate_thresholds.py` | `load_validation_orders()` | Lit **seulement** la validation, avec les mêmes fonctions que le subscriber |
| | `threshold_for_budget()` | Quantile (1 − budget) des scores |
| | `calibrate()` | Seuils, effectifs et parts signalés, accord des deux méthodes |
| | `frozen_status()` | Compare le calcul aux seuils déjà figés (absent, identique, conflit, autre version) |
| `common/detectors.py` | `score_both()` | Scores des deux méthodes |
| | `model_fingerprints()` | Empreintes des trois fichiers de modèles |
| | `load_detectors()` | Charge modèles et seuils, vérifie les empreintes (utilisée par le subscriber) |
| | `score_and_decide()` | Scores, décisions, seuils et version pour un lot (utilisée par le subscriber) |

## 6. Résultats (exécution du 2026-12-10)

19 168 commandes de validation, toutes éligibles.

| Méthode | Seuil figé | Commandes signalées | Part |
| --- | --- | --- | --- |
| Règle statistique | 7,046007 | 384 | 2,00 % |
| Isolation Forest | 0,639942 | 384 | 2,00 % |

Accord des deux méthodes sur la validation :

| Signalée par | Commandes |
| --- | --- |
| Les deux | 128 |
| La règle statistique seule | 256 |
| Isolation Forest seul | 256 |
| Aucune | 18 528 |

**Lecture.** Le seuil de la règle statistique (7,05) correspond à environ sept écarts robustes
au-dessus de l'habitude de la région. Il est plus élevé que le 98e percentile observé sur
l'apprentissage (6,27) ; de même pour Isolation Forest (0,640 contre 0,618). Les commandes de
mars à juin 2018 s'écartent donc un peu plus des références que celles de la période
d'apprentissage : c'est précisément pour cela que le seuil est fixé sur une période postérieure.

## 7. Contrôles

| Contrôle | Résultat |
| --- | --- |
| Seules des commandes de validation sont lues | OK |
| Chaque commande éligible a ses deux scores | OK |
| Part signalée à moins de 0,1 point du budget, pour chaque méthode | OK |
| Les quatre cases de l'accord font le total des commandes | OK |
| Relance avec la même version : fichier non réécrit (même empreinte) | OK |
| Garde du gel : calcul identique → « identique » ; seuil différent → « conflit » ; nouvelle version → « autre_version » ; aucun fichier → « absent » | OK |

## Points clés

- **Budget d'alertes.** Sans étiquette, le seuil traduit une capacité d'examen (2 % des
  commandes), pas un taux d'anomalies.
- **Validation pour le seuil.** Les modèles n'ont jamais vu ces commandes : le seuil est réglé
  dans les conditions de la production, et le test reste intact pour le bilan.
- **Seuils figés.** Empreintes des modèles et version enregistrées ; le script refuse de
  modifier des seuils figés sans nouvelle version, et le subscriber refuse de démarrer si un
  modèle a changé.
- **Même charge, cibles différentes.** Les deux méthodes signalent chacune 384 commandes de
  validation, mais seulement 128 en commun : elles ne repèrent pas les mêmes profils.
