# Étape 11 — Rejeu principal, exports Power BI, mesures et contrôles

*Projet « Livraisons et commandes atypiques » · 2026-12-11*

## Objectif

Faire passer **toutes les commandes** par Mosquitto avec les modèles et seuils figés, puis
produire les fichiers que Power BI importe, mesurer le débit et la latence, et contrôler toute
la chaîne.

## 1. Les décisions prises

| Point ouvert | Décision | Raison |
| --- | --- | --- |
| 1 — Périmètre du rejeu natif | **Toutes les commandes**, avec la période dans la dimension date | Power BI montre toute l'histoire (délais, régions, évolution) ; le segment `periode` isole le test pour lire les alertes « hors échantillon » |
| 2 — Lot de démonstration | Rejeu principal **jusqu'au 2018-08-26** ; la suite (2018-08-27 → 2018-10-17, **1 660 commandes**) est publiée pendant la démonstration sous le même `run_id` | Montrer de nouvelles commandes arriver, être notées et apparaître dans Power BI après actualisation |
| 6 — Modèle retenu | **Isolation Forest** (`detection.retained_model = iforest`) | Plus sensible aux deux altérations du test, charge d'alertes plus proche du budget (voir étape 12) ; la règle statistique reste dans `comparaison_methodes.csv` |

Configuration : `export.run_id = natif_v1`, `detection.retained_model = iforest`.

## 2. Le rejeu principal `natif_v1`

```powershell
# terminal 2
.\env\Scripts\python.exe scripts\07_subscriber.py --config config\config.json
# terminal 3
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --to-date 2018-08-26
```

| Étape | Effectif |
| --- | --- |
| Commandes publiées (livrées du 2016-10-11 au 2018-08-26) | 94 810 |
| Confirmées par le broker | 94 810 |
| Reçues, écrites en Bronze | 94 810 |
| Rejetées / doublons | 0 / 0 |
| Silver = Gold (une ligne par commande, toutes évaluées) | 94 810 |
| Signalées par la règle statistique / par Isolation Forest | 1 489 / 1 323 |

Durée : 474 s à 200 messages/s. **Aucune perte.**

Deux autres rejeux ont suivi : le scénario injecté `injecte_v1` (19 385 commandes, étape 12)
et un test de montée en cadence `test_cadence` (10 000 commandes à 1 000 messages/s).

## 3. Les exports Power BI (`08_export_gold.py`)

```powershell
.\env\Scripts\python.exe scripts\08_export_gold.py --config config\config.json
```

Le script relit Gold du rejeu `natif_v1` et **réécrit entièrement** `datalake/gold/export/` :

| Fichier | Lignes | Contenu |
| --- | --- | --- |
| `fact_commandes.csv` | 94 810 | Une ligne par commande ; score, seuil et décision d'Isolation Forest |
| `dim_date_livraison.csv` | 737 | Un jour par ligne du 2016-10-11 au 2018-10-17 : `date`, `annee`, `trimestre`, `mois`, `annee_mois`, `periode` |
| `dim_region.csv` | 27 | Une ligne par `customer_state` |
| `comparaison_methodes.csv` | 94 810 | Scores et décisions des deux méthodes, et `is_late` (hors modèle Power BI) |

- **La période** (`apprentissage`, `validation`, `test`) est ajoutée à la dimension date à partir
  des coupures du manifeste. Elle ne passe jamais dans le message.
- **Le calendrier va jusqu'au 2018-10-17**, dernier jour de la période de test, et pas
  seulement jusqu'au 2018-08-26 : les commandes du lot de démonstration, ajoutées en ligne au
  fait par le subscriber, trouvent ainsi leur jour dans la dimension sans reconstruire
  l'export.
- **Idempotent** : deux exécutions donnent des fichiers identiques (même empreinte), et le fait
  reconstruit est identique, ligne à ligne, au fait écrit en ligne par le subscriber (vérifié
  sur un rejeu de test).
- Les exports sont **versionnés** (environ 30 Mo) : le dépôt suffit pour ouvrir Power BI sans
  refaire le rejeu.

Douze contrôles bloquants : `order_id` unique, une ligne par commande Gold, aucune ligne
injectée, un seul `run_id`, un seul modèle, clés des dimensions uniques, intégrité
fait → dimensions, décision présente si et seulement si la commande est évaluée, mêmes
commandes dans la comparaison.

## 4. Débit et latence (`11_measure_pipeline.py`)

Latence d'une commande = `decided_at − published_at`, deux horloges UTC de la même machine.

| Rejeu | Cadence demandée | Débit mesuré (commandes décidées/s) | Latence médiane | 95e percentile | Maximum |
| --- | --- | --- | --- | --- | --- |
| `natif_v1` | 200/s | 200,17 | 2,54 s | 4,79 s | 5,08 s |
| `injecte_v1` | 200/s | 191,66 | 2,53 s | 4,81 s | 5,12 s |
| `test_cadence` | 1 000/s | 736,0 | 2,67 s | 4,86 s | 5,17 s |

**Lecture.**

- La latence vient presque entièrement de l'**écriture par lots de 5 s** : une commande attend
  en moyenne la moitié d'un lot (≈ 2,5 s), au pire un lot entier (≈ 5 s). Le traitement
  lui-même est négligeable.
- À 1 000 messages/s, le publisher a tenu la cadence (998,5 messages/s observés) et aucune
  commande n'a été perdue. Le débit mesuré (736/s) est plus bas, car il inclut l'attente du
  dernier lot de 5 s sur un rejeu de 10 s seulement ; la latence, elle, ne se dégrade pas.

**Bilans.** Pour les trois rejeux : messages émis = confirmés par le broker = reçus = lignes
Bronze = lignes Silver = lignes Gold, et **0** commande émise non conservée.

## 5. Contrôles transverses (`run_checks.py`)

```powershell
.\env\Scripts\python.exe scripts\run_checks.py --config config\config.json
```

**29 contrôles, tous OK** :

| Domaine | Contrôles |
| --- | --- |
| Source → table commande | Mêmes commandes ; mêmes totaux de prix et de fret que les articles du périmètre relus dans les CSV |
| Périodes | Aucun jour dans deux périodes ; effectifs du manifeste |
| Silver et Gold | `order_id` unique ; aucune commande publiée perdue ; mêmes commandes ; mêmes totaux prix et fret que la table commande ; score présent si et seulement si éligible ; `evaluated` = éligible |
| Export | `order_id` unique ; un seul `run_id` et un seul modèle ; aucune ligne injectée ; mêmes commandes et totaux que Gold ; clés et intégrité des dimensions |
| Ordre des étapes | Seuils figés avant tout fichier de résultats sur le test |

Le script écrit aussi `results/controles.json` avec les **valeurs de référence des mesures
Power BI** (voir `docs/mesures_dax.md`), toutes périodes et période de test seule.

## 6. Le lot de démonstration (à faire devant l'enseignant)

```powershell
# subscriber lancé (terminal 2), puis :
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --from-date 2018-08-27 --rate 20
```

Les 1 660 commandes arrivent en environ 80 s, sont notées et **ajoutées en ligne** à
`fact_commandes.csv` (même `run_id`, modèle retenu). Dans Power BI : **Actualiser**.

## Points clés

- **Tout est passé par le broker.** 94 810 commandes publiées, 94 810 conservées et notées,
  sans perte ni doublon.
- **Un seul rejeu et un seul modèle dans Power BI.** `natif_v1` et Isolation Forest ; la
  règle statistique reste disponible à part, et aucune commande injectée n'entre dans
  l'export.
- **La période dans la dimension date.** Elle permet de lire les alertes sur la seule période
  de test, la seule où les modèles n'ont rien appris.
- **Latence dominée par les lots.** Environ 2,5 s en médiane et 5 s au maximum, même à
  1 000 messages/s : c'est le prix de l'écriture groupée toutes les 5 secondes.
- **Contrôles de bout en bout.** Les mêmes totaux de prix et de fret se retrouvent de la
  source jusqu'au fichier importé par Power BI.
