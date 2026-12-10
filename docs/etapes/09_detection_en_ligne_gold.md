# Étape 9 — Détection en ligne et couche Gold

*Projet « Livraisons et commandes atypiques » · 2026-12-10*

## Objectif

Le subscriber **note chaque commande au moment où il la reçoit**, avec les deux méthodes et
les seuils figés, puis écrit le résultat dans la troisième couche du Data Lake : **Gold**.

```
MQTT -> 07_subscriber -> Bronze -> Silver -> détection (2 méthodes, seuils figés) -> Gold
                                                                           |
                       (natif + run_id retenu + modèle retenu) -> gold/export/fact_commandes.csv
```

## 1. Ce qui change dans le subscriber

| Moment | Avant | Maintenant |
| --- | --- | --- |
| Démarrage | Connexion au broker | **Chargement des modèles et des seuils figés** (`load_detectors`), puis connexion. Refus de démarrer si un fichier manque ou si un modèle a changé depuis le gel |
| Chaque lot de 5 s | Bronze, rejets, Silver | Bronze, rejets, Silver, **détection, Gold**, et si besoin **export Power BI** |
| Compteurs | reçus, rejetés, doublons, écrits en Silver, éligibles, non éligibles | + **évalués, signalés par chaque méthode, ajoutés à l'export** |

Le subscriber ne lit toujours **ni `source/` ni `work/`** : il ne connaît que les messages
reçus et les fichiers de `models/`.

## 2. La couche Gold

`datalake/gold/scenario=<s>/run_id=<r>/part-*.parquet` : une ligne par commande, c'est-à-dire
les colonnes Silver plus :

| Colonne | Contenu |
| --- | --- |
| `score_stat`, `score_iforest` | Score de chaque méthode ; **vide** si la commande n'est pas éligible |
| `flag_stat`, `flag_iforest` | 1 si score > seuil, 0 sinon ; **vide** si non évaluée |
| `threshold_stat`, `threshold_iforest` | Seuil figé appliqué (7,046007 et 0,639942) |
| `model_version` | Version des seuils et modèles (`v1`) |
| `evaluated` | 1 si la commande a été notée, 0 sinon |
| `decided_at` | Heure UTC de la décision (sert à mesurer la latence avec `published_at`) |

Gold garde **les deux méthodes**, pour toutes les commandes. Le choix d'un seul modèle pour
Power BI se fait seulement à l'export.

## 3. L'export Power BI en ligne

À chaque lot, les nouvelles lignes sont ajoutées à `gold/export/fact_commandes.csv`
**uniquement si** les trois conditions sont réunies :

1. `scenario = natif` (une ligne injectée n'y entre **jamais**) ;
2. `run_id` = `export.run_id` de la configuration (un seul rejeu alimente Power BI) ;
3. un modèle est retenu (`detection.retained_model`, point ouvert 6).

Tant que le modèle n'est pas choisi, l'export en ligne est désactivé ; Gold reste complet, et
`08_export_gold.py` reconstruira l'export à partir de Gold.

Le format du fait est défini une seule fois dans `common/export.py` (`gold_to_fact`,
`append_fact`), pour que le subscriber et le script 08 produisent exactement les mêmes
lignes. `decision` vaut `signalee`, `non_signalee`, ou reste vide si la commande n'est pas
évaluée.

## 4. Le code

| Fichier | Fonction | Rôle |
| --- | --- | --- |
| `common/detectors.py` | `load_detectors()` | Charge règle, modèle, description et seuils ; vérifie les empreintes des modèles |
| | `score_and_decide()` | Ajoute à un lot Silver les scores, décisions, seuils, version, `evaluated` et `decided_at` |
| `common/export.py` | `gold_to_fact()` | Met des lignes Gold au format du fait, pour le modèle retenu |
| | `append_fact()` | Ajoute ces lignes au CSV (en-tête une seule fois) |
| `07_subscriber.py` | `export_target()` | Lit dans la configuration le rejeu et le modèle de l'export |
| | `write_gold()` | Note le lot, écrit Gold, alimente l'export si les trois conditions sont réunies |
| | `process_batch()` | Enchaîne Bronze, rejets, Silver, puis `write_gold()` |

## 5. Les tests réalisés (2026-12-10)

Broker lancé sur le port 1884, `run_id` de test distincts du futur rejeu principal.

### Test 1 — Parcours complet jusqu'à Gold (`test_gold`)

300 commandes livrées à partir du 2018-04-01, 100 messages/s, `--duplicate-every 50`,
`--send-invalid`.

| Étape | Effectif |
| --- | --- |
| Émis et confirmés par le broker | 309 / 309 (300 commandes + 6 doublons + 3 invalides) |
| Bronze `test_gold` | 308 (le troisième message invalide, illisible, est rangé dans `inconnu`) |
| Rejetés avec motif | 3 |
| Doublons écartés | 6 |
| Silver | 300 lignes, 300 `event_id` distincts |
| **Gold** | **300 lignes, 300 évaluées** |
| Signalées | règle statistique 5, Isolation Forest 7 (3 par les deux) |

Heure de décision moins heure de publication, sur ce petit lot : médiane 1,54 s, 95e
percentile 4,87 s, maximum 5,02 s. Ce délai vient surtout de l'attente du lot de 5 s ; la
mesure officielle du débit et de la latence sera faite par le script 11.

### Test 2 — Mêmes scores en ligne et hors ligne

Les scores Gold des 300 commandes ont été recalculés hors ligne avec les mêmes fonctions, à
partir de `work/` : **écart maximal 0,0** pour les deux méthodes. Pour chaque ligne, `flag` vaut
bien 1 exactement quand le score dépasse le seuil.

### Test 3 — Commande non évaluée

Une ligne marquée non éligible passée dans `score_and_decide()` ressort avec `evaluated = 0`,
scores et décisions **vides** (pas 0) ; une ligne éligible du même lot est notée normalement.

### Test 4 — Modèle modifié après le gel

Copie des modèles avec `stat_rule.json` modifié : le subscriber refuse de démarrer
(« Modèles modifiés depuis le gel des seuils : stat_rule.json »).

### Test 5 — Export en ligne réservé au natif

Dans un Data Lake de test séparé, avec `export.run_id = test_export` et Isolation Forest
retenu : 120 commandes natives puis 20 commandes publiées en scénario `injecte` sous le même
`run_id`.

| Contrôle | Résultat |
| --- | --- |
| Lignes ajoutées à `fact_commandes.csv` | 120 (lot natif) ; 0 (lot injecté) |
| `order_id` unique dans l'export | Oui |
| Un seul `run_id` et un seul modèle | `test_export`, `iforest` |
| Lignes injectées dans l'export | Aucune (elles sont en Gold, partition `scenario=injecte`) |
| Décisions | 114 `non_signalee`, 6 `signalee` |

## 6. Lire Gold

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche gold --run-id test_gold -n 1
```

## Points clés

- **Notation au fil de l'eau.** Chaque commande reçue est notée dans le lot de 5 s qui suit,
  avec des modèles et des seuils figés avant le rejeu.
- **Mêmes fonctions partout.** Les scores calculés par le subscriber sont identiques, à la
  décimale près, à ceux calculés hors ligne : le pipeline en ligne ne dérive pas du modèle
  entraîné.
- **Non évaluée ≠ normale.** Une commande non éligible a `evaluated = 0` et des scores vides.
- **Garde-fous.** Le subscriber refuse des modèles modifiés après le gel ; l'export Power BI
  n'accepte qu'un seul rejeu natif et un seul modèle, jamais une ligne injectée.
- **Gold garde les deux méthodes.** La comparaison des méthodes reste possible ; le choix du
  modèle n'intervient qu'à l'export.
