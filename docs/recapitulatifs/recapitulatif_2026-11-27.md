# Récapitulatif du projet au 27 novembre 2026

**Pilotage des livraisons et détection de commandes atypiques**

Master Business Analytics (ESPRIT) · Olist · MQTT (Mosquitto) · Data Lake Bronze / Silver / Gold · Power BI

*Ce document fait le point sur tout ce qui a été réalisé jusqu'à la livraison actuelle :
ce qui a été construit, comment, pourquoi, avec quels résultats, et ce qui reste à faire.
Tous les chiffres viennent d'exécutions réelles des scripts.*

---

## 1. Le projet en une page

**Le besoin.** Une entreprise de distribution en ligne veut améliorer sa qualité de service :
comprendre les retards de livraison, repérer les frais de transport inhabituels et savoir
quelles commandes examiner en priorité.

**La réponse.** Une chaîne de traitement complète :

```
3 CSV Olist -> table commande -> publisher -> MQTT (Mosquitto) -> subscriber
            -> Data Lake (Bronze -> Silver -> Gold) -> 2 détecteurs -> Power BI
```

Les commandes réelles d'Olist (2016–2018) sont **rejouées** : elles sont renvoyées une par
une dans l'ordre de leurs livraisons, comme si elles arrivaient aujourd'hui. Le système les
reçoit en continu (**streaming d'événements**), les conserve, puis les détecteurs
signalent les profils atypiques. C'est un **diagnostic après livraison**, pas une prédiction
de retard.

**Trois règles qui guident tout le projet :**

1. **Une commande = une ligne = un message.** Les articles sont regroupés par commande
   avant toute jointure.
2. **Retard ≠ anomalie.** Le retard vient de la date promise ; l'alerte vient du modèle.
   Aucun des deux ne sert d'étiquette à l'autre.
3. **Natif ≠ injecté.** Les altérations artificielles de test ne se mélangent jamais aux
   vraies données ni au rapport Power BI.

---

## 2. Où en est le projet

| Semaine | Jalon attendu par l'énoncé | État |
| --- | --- | --- |
| 1 | Table commande unique et premier échange MQTT vérifié | **Atteint** |
| 2 | Bronze et Silver lisibles ; une première méthode de détection fonctionne | **Bronze et Silver atteints** ; détection : prochaine étape |
| 3 | Modèles et seuils figés ; détection et Gold intégrés | À venir |
| 4 | PBIX et archive ZIP reproductibles | À venir |

| Tâche | État |
| --- | --- |
| Dépôt Git, arborescence, configuration, environnement Python | Fait |
| Installation de Mosquitto et test `business/test` | Fait |
| Téléchargement et lecture des données ; dictionnaire | Fait |
| Table commande (agrégation par `order_id` + jointures contrôlées) | Fait |
| Fonctions communes de calcul (durée, ratio, retard) | Fait |
| Découpage chronologique apprentissage / validation / test | Fait |
| Contrat du message et règles de qualité | Fait |
| Publisher MQTT | Fait |
| Subscriber : Bronze, rejets, Silver | Fait |
| Tests : parcours, doublon, message invalide, coupure, reprise | Faits et réussis |
| Documentation PDF de chaque étape + guide des terminaux | Fait |
| Règle statistique, Isolation Forest, seuils, Gold | À faire |
| Rejeu principal des 96 470 commandes | À faire, après le gel des seuils |
| Exports et rapport Power BI, rapport final, archive ZIP | À faire |

---

## 3. Ce qui a été fait, étape par étape

### Étape 0 — Mise en place

- **Dépôt Git** sur la branche `main`, privé sur GitHub, avec un contrôle automatique des
  messages de commit et une convention `type: description` en français.
- **Environnement Python isolé** (`env/`) et versions figées dans `requirements.txt` :
  paho-mqtt 2.2.0, pandas 3.1.1, numpy 2.5.5, pyarrow 26.0.1, scikit-learn 1.9.1,
  joblib 1.6.0, openpyxl 3.1.5.
- **Configuration centralisée** dans `config/config.json` : port 1884, topic
  `business/livraisons`, QoS 1, cadence 200 messages/s, lots de 5 s, parts 60/20/20,
  budget d'alertes 2 %, graine 42. Aucun paramètre n'est écrit dans le code des scripts.
- **Mosquitto 2.1.4** installé ; le test à trois terminaux sur `business/test` a affiché
  `business/test bonjour`. Le port 1884 évite le service Windows qui occupe le 1883.
- **Données** : archive officielle Kaggle (version 2 du 2021-10-01, licence CC BY-NC-SA 4.0),
  dont seuls les 3 CSV utiles sont extraits, avec leur empreinte SHA-256 consignée.

### Étape 1 — Lecture des sources (`00_profile_sources.py`)

Le script lit les trois CSV **sans rien modifier** et mesure tout : colonnes, types,
manquants, unicité des clés, correspondance entre tables.

| Fichier | Lignes | Clé unique |
| --- | --- | --- |
| orders | 99 441 | `order_id` : oui |
| order_items | 112 650 | (`order_id`, `order_item_id`) : oui |
| customers | 99 441 | `customer_id` : oui |

**Découverte clé** : `order_items` contient **une ligne par article**, sans colonne quantité.
Deux unités du même produit occupent deux lignes. 9 803 commandes ont plusieurs lignes, et
une commande en a jusqu'à 21.

### Étape 2 — Table commande (`01_prepare_orders.py`)

1. **Agrégation** des articles par `order_id` : somme des prix, somme du fret, nombre
   d'articles.
2. **Jointures gauches** : commandes ← agrégat, puis ← clients, avec `validate=` qui refuse
   toute multiplication de lignes.
3. **Périmètre** : statut `delivered` avec une date de livraison client.

Exemple réel : la commande `005d9a54…` passe de 3 lignes d'articles (dont deux fois le même
produit) à **une ligne** : valeur 99,97, fret 45,28, 3 articles.

| Résultat | Valeur |
| --- | --- |
| Commandes livrées | 96 478 |
| **Commandes rejouables** (avec date de livraison) | **96 470** |
| Commandes hors rejeu (sans date, motif `date_livraison_absente`) | 8 |
| Lignes d'articles correspondantes | 110 189 |
| Total des prix sur le périmètre | 13 220 248,93 (identique avant et après) |
| Total du fret sur le périmètre | 2 198 145,90 (identique avant et après) |
| Contrôles | 13 sur 13 réussis |

**Preuve par l'absurde** : une jointure directe des articles, sans agrégation, aurait
produit **113 425 lignes pour 99 441 commandes**. Le garde-fou `validate` la bloque.

### Étape 3 — Variables et découpage (`common/features.py`, `02_split_periods.py`)

**Les variables** sont calculées par une seule série de fonctions, utilisées hors ligne et
dans le subscriber : durée achat → livraison en jours décimaux, ratio fret / valeur, jour
calendaire, retard (`is_late`, `late_days`). Une livraison le jour promis est à l'heure :
23 h 59 le jour promis → à l'heure ; 00 h 01 le lendemain → 1 jour de retard.

**Le découpage** est chronologique et coupe sur des jours entiers :

| Période | Commandes | Part | Du | Au | Usage |
| --- | --- | --- | --- | --- | --- |
| Apprentissage | 57 917 | 60,04 % | 2016-10-11 | 2018-03-20 | Apprendre le profil habituel |
| Validation | 19 168 | 19,87 % | 2018-03-21 | 2018-06-07 | Régler les seuils (~2 % d'alertes) |
| Test | 19 385 | 20,09 % | 2018-06-08 | 2018-10-17 | Bilan final, sans rien ajuster |

Pourquoi chronologique : un tirage au hasard ferait « voir le futur » au modèle.

### Étape 4 — Contrat du message et qualité (`common/quality.py`)

Un message MQTT = **une commande complète** en JSON, avec 12 champs : identifiants
(`event_id = run_id:order_id`, `run_id`, `scenario`, `order_id`), heure d'émission
`published_at`, trois dates, région, valeur, fret, nombre d'articles.

Trois niveaux de qualité :

| Niveau | Exemple | Conséquence |
| --- | --- | --- |
| **Rejet** | Texte qui n'est pas du JSON | Isolé dans `bronze/rejets/` avec un motif ; le flux continue |
| **Non éligible** | Livraison antérieure à l'achat | Gardé en Silver avec un motif ; ne sera pas noté |
| **Éligible** | Commande complète et cohérente | Sera notée par les détecteurs |

7 motifs de rejet et 7 motifs de non-éligibilité ; 17 messages de test, tous classés
correctement. Une région absente laisse la commande éligible : on n'invente aucune région.

### Étape 5 — Le flux MQTT jusqu'à Silver (`06_publisher.py`, `07_subscriber.py`)

- **Publisher** : lit la table commande, l'envoie dans l'ordre des livraisons, une commande
  par message, en QoS 1, à cadence réglable. Il attend la confirmation du broker pour chaque
  message et écrit un bilan.
- **Subscriber** : tourne seul en continu. À la réception, il dépose seulement le message dans
  une file. Toutes les 5 s, il traite un lot :
  1. **Bronze** : il ajoute chaque message tel que reçu.
  2. **Rejets** : il met à part les messages illisibles, avec leur motif.
  3. **Silver** : il type les données, calcule les variables, attribue le statut de qualité,
     et ne garde qu'une ligne par `event_id`.

  Sa session est persistante : le broker garde les messages pendant une coupure. À la
  relance, il relit Silver et reconnaît les commandes déjà enregistrées.

```
datalake/
├── bronze/scenario=natif/run_id=<r>/events.jsonl      toutes les réceptions
├── bronze/rejets/run_id=<r>/rejets.jsonl              rejets + motif
└── silver/scenario=natif/run_id=<r>/part-*.parquet    une ligne par commande
```

---

## 4. Les tests réalisés

| Test | Ce qu'on a fait | Résultat |
| --- | --- | --- |
| Parcours complet | 200 commandes publiées et suivies de Bronze à Silver | 200 lignes en Silver, toutes éligibles |
| Doublon de transport | 4 messages republiés à l'identique | Présents 2 fois en Bronze, **1 fois** en Silver |
| Message invalide | 3 messages défectueux envoyés | 3 rejets motivés, le reste traité normalement |
| Bilan | — | **207 émis = 200 conservés + 4 doublons + 3 rejets** |
| Coupure | 300 commandes publiées pendant que le subscriber était arrêté | **300/300 reçues** à la relance |
| Reprise | 200 commandes republiées après la relance | **200 doublons** reconnus, rien écrit en double |
| Montée en cadence | — | À faire (débit, latence médiane et 95e percentile) |

Exemple de suivi : la commande `3dfab376…` a 3 réceptions en Bronze (doublon + republication)
et **une seule ligne en Silver** : région ES, livrée en 11,17 jours, ratio de fret 0,218, à
l'heure, statut `ok`. Temps de transport mesuré entre `published_at` et `received_at` :
moins d'une milliseconde.

---

## 5. Les scripts et outils livrés

| Fichier | Rôle | Sortie |
| --- | --- | --- |
| `scripts/00_profile_sources.py` | Profil des 3 CSV (lecture seule) | `quality/profil_sources.json` |
| `scripts/01_prepare_orders.py` | Table commande | `work/orders_prepared.parquet`, `quality/hors_rejeu.csv`, `quality/controles_jointures.json` |
| `scripts/02_split_periods.py` | Découpage chronologique | `work/orders_split.parquet`, `models/manifest_periodes.json` |
| `scripts/06_publisher.py` | Rejeu MQTT | Messages sur `business/livraisons`, `results/publisher_<run_id>.json` |
| `scripts/07_subscriber.py` | Réception, Bronze, rejets, Silver | `datalake/…`, `results/subscriber_<run_id>.json` |
| `scripts/common/config.py` | Lecture et vérification de la configuration | — |
| `scripts/common/features.py` | Calcul des variables (une seule source) | — |
| `scripts/common/quality.py` | Contrat du message, rejets, statuts | — |
| `scripts/common/lake_io.py` | Chemins et écritures du Data Lake | — |
| `scripts/outils/lire_couche.py` | Lire Bronze, rejets, Silver ; suivre une commande | Affichage |
| `scripts/outils/docs_vers_pdf.py` | Documentation Markdown → PDF | `docs/pdf/` |

Chaque script lit ses paramètres dans la configuration, journalise ce qu'il lit et écrit,
s'arrête avec un code d'erreur si un contrôle échoue, et donne le même résultat à chaque
exécution.

---

## 6. Décisions prises

| Sujet | Décision | Raison |
| --- | --- | --- |
| Format de configuration | Un seul fichier JSON | Pas de bibliothèque supplémentaire |
| Port du broker | 1884 | Le 1883 est occupé par le service Windows de Mosquitto |
| Grain | Une ligne et un message par commande | Agrégation avant jointure |
| `n_items` sans article | Laissé vide, jamais 0 | Aucune valeur inventée |
| `event_id` | `run_id:order_id` | Déterministe : reconnaît les doublons |
| Champs obligatoires du message | `event_id`, `run_id`, `scenario`, `order_id` | `scenario` sert à séparer natif et injecté |
| Écriture | Lots de 5 s, en ajout | Ne jamais réécrire l'historique ; garder le débit |
| Session MQTT | Identifiant fixe, session persistante | Aucune perte pendant une coupure |
| **Règle statistique** (point ouvert n°3) | **Médiane et écart absolu médian ; score = maximum des deux écarts** | Résiste aux valeurs extrêmes |

## 7. Points ouverts restants

| N° | Question | État |
| --- | --- | --- |
| 1 | Rejouer toutes les commandes ou seulement le test ? | Recommandation : **toutes**, et évaluer sur le test seul ; à confirmer avec l'enseignant |
| 2 | Lot de la démonstration | Proposition : arrêter le rejeu à une date de coupure, publier la suite pendant la démo |
| 4 | Effectif minimal par région avant repli global | À fixer après examen de la répartition des 27 régions |
| 5 | Transformations et réglages d'Isolation Forest | À décider (semaine 3) |
| 6 | Modèle retenu pour Power BI | À décider après comparaison |
| 7 | Type d'altération par commande injectée | À décider (semaine 3) |

## 8. Limites connues (à reprendre dans le rapport)

- Les données couvrent une période partielle (2016–2018) et uniquement des commandes
  livrées : les conclusions se généralisent mal.
- L'unité monétaire n'est pas indiquée dans les métadonnées de la source : à vérifier avant
  de la nommer.
- Le subscriber acquitte les messages à leur réception : un arrêt **brutal** ferait perdre
  au plus 5 s de messages. Un arrêt par Ctrl+C ne perd rien.
- Le broker garde au plus 1 000 messages pour un client déconnecté (réglage par défaut).
- La période de test (été et automne 2018) peut avoir une saisonnalité différente de
  l'apprentissage.

---

## 9. Ce qui est sur GitHub et ce qui reste en local

| Sur GitHub (dépôt privé) | En local seulement (reconstructible) |
| --- | --- |
| Tout le code, la configuration d'exemple, `requirements.txt` | Les 3 CSV Olist (41 Mo) |
| README, fiches d'étape, guide, dictionnaire, journal, PDF | L'environnement Python (426 Mo) |
| Manifeste des périodes, contrôles de jointure, bilans des tests | `work/` et le Data Lake |

Quelqu'un qui clone le dépôt et suit le README reconstruit tout sur son poste. La remise
officielle sera une **archive ZIP** construite en semaine 4.

Historique avant ce récapitulatif : **21 commits**, tous au nom d'Ahmed Ben Arfa, de `chore: mise en place du dépôt,
arborescence et configuration` à `docs: décision sur la dispersion de la règle statistique`.

---

## 10. Prochaines étapes

1. **`03_fit_stat_rule.py`** : références par région (médiane et écart absolu médian de la
   durée et du ratio de fret), calculées sur l'apprentissage, avec repli global.
2. **`04_fit_iforest.py`** : Isolation Forest sur l'apprentissage, graine fixée.
3. **`05_calibrate_thresholds.py`** : seuils réglés sur la validation, puis **figés**.
4. **`common/detectors.py`** et la détection dans le subscriber : écriture de **Gold**.
5. **Rejeu principal** des 96 470 commandes : Bronze, Silver et Gold complets.
6. Exports pour Power BI, injections de test, évaluation, mesure du débit et de la latence,
   contrôles transverses, puis Power BI, rapport et archive ZIP.

## 11. Notions clés du projet

**Agrégation avant jointure.** La table des articles contient une ligne par unité achetée.
Si on la joignait directement aux commandes, chaque commande serait répétée autant de fois
qu'elle a d'articles, et ses dates, sa région et ses montants seraient comptés plusieurs fois.
On regroupe donc d'abord les articles par `order_id` (somme des prix, somme du fret, nombre
d'articles), puis on joint. La commande `005d9a54…` passe ainsi de 3 lignes à 1.

**Rejeu et streaming d'événements.** Les commandes sont historiques. Le publisher les renvoie
une par une, dans l'ordre réel des livraisons, comme si elles arrivaient maintenant. Le
subscriber les reçoit en continu et les traite par micro-lots de 5 secondes. C'est un flux
d'événements rejoué : le transport et le traitement sont réels, seule la source est simulée.

**Broker, topic, publisher, subscriber.** Le publisher envoie les messages au broker
Mosquitto sur un canal nommé (le topic `business/livraisons`). Le broker les distribue au
subscriber abonné à ce canal. Le broker transporte, il ne calcule rien et ne remplace pas le
Data Lake.

**QoS 1 et doublons.** Avec la qualité de service 1, le broker garantit qu'un message arrive
« au moins une fois ». Il peut donc arriver deux fois. Chaque message porte un `event_id`
stable (`run_id:order_id`), ce qui permet de reconnaître et d'écarter un doublon.

**Les trois couches du Data Lake.** Bronze conserve chaque message exactement tel qu'il a été
reçu, doublons compris, pour pouvoir tout vérifier et tout rejouer. Silver conserve une ligne
contrôlée, typée et enrichie par commande. Gold ajoutera les scores, les seuils et les
décisions des détecteurs.

**Rejet, non éligible, éligible.** Un rejet concerne la forme : le message est illisible, il
est isolé avec un motif. Une commande non éligible a un message lisible, mais une donnée
absente ou incohérente : elle est conservée avec un motif, sans score. Une commande éligible
sera notée par les détecteurs. Une commande non évaluée n'est pas déclarée normale.

**Découpage chronologique.** Les détecteurs apprennent le profil habituel des commandes sur
la période la plus ancienne (apprentissage). Leurs seuils sont réglés sur la période suivante
(validation), puis évalués sur la plus récente (test), sans retouche. Un découpage au hasard
laisserait le modèle s'appuyer sur des commandes postérieures à celles qu'il évalue.

**Bilan du flux.** Lors du test de parcours, 207 messages ont été émis : 200 commandes
conservées en Silver, 4 doublons écartés et 3 messages rejetés avec un motif. Lors du test
de coupure, les 300 commandes publiées pendant l'arrêt du subscriber ont toutes été reçues à
sa relance, grâce à la session persistante.
