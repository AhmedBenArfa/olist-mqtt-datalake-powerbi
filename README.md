# Pilotage des livraisons et détection de commandes atypiques

**Projet de logistique commerciale — Olist · MQTT (Mosquitto) · Data Lake Bronze / Silver / Gold · Power BI**

Master Business Analytics (ESPRIT) · projet d'un mois · groupe de trois étudiants.

---

## 1. Le problème métier

Une entreprise de distribution en ligne veut améliorer sa **qualité de service** :

- **comprendre les retards** de livraison : où et quand le service se dégrade-t-il ?
- **examiner les frais de transport inhabituels** par rapport à la valeur des commandes ;
- **prioriser les commandes à analyser** plutôt que de tout passer en revue à la main.

Le projet construit une chaîne complète qui **reçoit des commandes livrées**, **conserve
leur historique** et **signale les profils atypiques**, puis restitue le tout dans un rapport
Power BI destiné aux responsables business (deux pages d'analyse, une fiche par commande, une
page de contrôle des méthodes et une page pour le lot publié en direct).

> **Ce que fait le modèle — et ce qu'il ne fait pas.**
> Il réalise un **diagnostic après livraison** : il repère des commandes dont la durée ou les
> frais sortent de l'ordinaire. Il **ne prédit pas** un retard avant expédition, ne désigne
> **aucune faute** de transporteur et ne conclut à **aucune fraude**. Une alerte signifie
> « commande à examiner », rien de plus.

### Trois règles qui traversent tout le projet

1. **Une commande = une ligne = un événement.** Les articles sont agrégés par `order_id`
   *avant* toute jointure : aucun volume ni montant n'est multiplié.
2. **Retard ≠ anomalie.** Le retard vient de la date promise (indicateur métier) ; l'alerte
   vient du modèle. Aucun des deux ne sert d'étiquette à l'autre.
3. **Natif ≠ injecté.** Les altérations artificielles servent uniquement à tester les
   détecteurs ; elles n'entrent jamais dans l'export commercial ni dans Power BI.

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph HL["Hors ligne (scripts 01 à 05)"]
        CSV["3 CSV Olist<br/>source/"] --> P01["01 Table commande<br/>agrégation + jointures"]
        P01 --> P02["02 Découpage<br/>chronologique 60/20/20"]
        P02 --> P03["03 Règle statistique<br/>(apprentissage)"]
        P02 --> P04["04 Isolation Forest<br/>(apprentissage)"]
        P03 --> P05["05 Seuils<br/>(validation)"]
        P04 --> P05
        P05 --> MOD[("models/")]
    end

    subgraph FLUX["Flux automatique (scripts 06 et 07)"]
        PUB["06 Publisher<br/>rejeu par date de livraison"] -- "MQTT · business/livraisons<br/>QoS 1 · port 1884" --> BRK(("Mosquitto"))
        BRK --> SUB["07 Subscriber<br/>par lots de 5 s"]
        SUB --> BR["Bronze<br/>JSONL brut"]
        SUB --> SI["Silver<br/>Parquet typé, dédoublonné"]
        SUB --> GO["Gold<br/>Parquet scores + décisions"]
    end

    P02 --> PUB
    MOD --> SUB
    GO --> EXP["08 Export Gold<br/>CSV en étoile"]
    EXP --> PBI["Power BI Desktop<br/>5 pages · Actualiser"]
```

- **Hors ligne** : préparation, découpage, entraînement et calibration tournent une seule fois.
- **En ligne** : une fois lancé, le subscriber reçoit, contrôle, score et écrit **sans
  intervention**. Il ne lit jamais les CSV sources : il ne connaît que les messages reçus
  et les artefacts de `models/`.
- **Restitution** : Power BI importe un instantané des exports ; après un nouveau lot, il faut
  cliquer sur **Actualiser**.

### Le Data Lake local

| Couche | Format | Contenu | Usage |
| --- | --- | --- | --- |
| **Bronze** | JSONL | Messages bruts tels que reçus + métadonnées de réception ; doublons conservés ; rejets motivés à part | Rejouer et vérifier la collecte |
| **Silver** | Parquet | Une ligne contrôlée et typée par `event_id`, variables calculées, statut et motif de qualité | Préparer le modèle et les calculs |
| **Gold** | Parquet + CSV | Scores, seuils, décisions des deux méthodes ; exports en étoile pour Power BI | Analyser les alertes et l'activité |

Chaque couche est partitionnée par `scenario` (`natif` / `injecte`) et par `run_id`, ce qui
garantit la traçabilité d'une commande de Bronze jusqu'au rapport.

---

## 3. Données

**Brazilian E-Commerce Public Dataset by Olist** — environ 100 000 commandes réelles anonymisées
passées sur des places de marché brésiliennes entre 2016 et 2018.
Source : <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce> · licence **CC BY-NC-SA 4.0**.

| Fichier | Colonnes utilisées | Rôle |
| --- | --- | --- |
| `olist_orders_dataset.csv` | `order_id`, `customer_id`, `order_status`, `order_purchase_timestamp`, `order_delivered_customer_date`, `order_estimated_delivery_date` | Commandes et dates |
| `olist_order_items_dataset.csv` | `order_id`, `order_item_id`, `price`, `freight_value` | Articles, agrégés par commande |
| `olist_customers_dataset.csv` | `customer_id`, `customer_state` | Région client |

- **Périmètre** : commandes au statut `delivered` avec une date de livraison client. Les
  commandes livrées sans date sont tracées dans `quality/hors_rejeu.csv`, hors rejeu.
- **Découpage chronologique** par jour de livraison : ~60 % apprentissage, ~20 % validation,
  ~20 % test. Références et modèle sont ajustés sur l'apprentissage, les seuils sur la
  validation ; le test ne sert qu'au bilan final.
- Les CSV ne sont **pas versionnés** : les déposer dans `source/` (voir `source/README.md`).
- Unité monétaire : celle de la source, sans conversion. *Articles + fret* n'est ni une marge
  ni le chiffre d'affaires d'Olist.

Le détail des champs, types, effectifs et taux de valeurs manquantes est consigné dans
[`docs/dictionnaire_donnees.md`](docs/dictionnaire_donnees.md).

---

## 4. Détection des commandes atypiques

Deux méthodes comparées sur le **même périmètre** (commandes éligibles) :

| | Règle statistique | Isolation Forest |
| --- | --- | --- |
| Variables | Durée achat → livraison ; ratio fret / valeur des articles | Valeur des articles, fret, ratio de fret (logarithme) ; durée |
| Contexte | Références par région (au moins 30 commandes d'apprentissage), sinon repli global | Profil multivarié de toutes les commandes éligibles |
| Ajustement | Apprentissage | Apprentissage, graine fixée |
| Seuil | Validation, ~2 % de commandes signalées | Validation, ~2 % de commandes signalées |

- Les deux scores **augmentent** avec le caractère inhabituel. Décision : `score > seuil`.
- Une fois calibrés, **les seuils sont figés** avant toute lecture du test.
- Une commande **non éligible** (dates inexploitables, montants incohérents, sans article)
  est conservée avec un **score vide et un motif** : non évaluée ne veut pas dire normale.
- Un seul modèle alimente l'export Power BI ; l'autre reste dans `comparaison_methodes.csv`.

### Évaluation sans étiquette

La base ne fournit **aucune étiquette d'anomalie** : pas de F1-score ni de précision. L'évaluation
repose sur :

| Indicateur | Lecture |
| --- | --- |
| Part des altérations signalées (fret × 5 ou livraison + 15 jours sur ~1 % du test) | Sensibilité aux scénarios artificiels, par type et par méthode |
| Taux de signalement natif | Charge d'examen réelle face à la cible de 2 % |
| Accord des détecteurs | Commandes signalées par les deux, une seule, aucune |
| Croisement alerte × retard observé | Analyse descriptive ; le retard n'est pas un label |
| Examen de 20 cas (10 très signalés, 10 tirés au hasard) | Classement justifiable / suspect / incertain, exploratoire |

---

## 5. Outils

| Besoin | Outil |
| --- | --- |
| Développement et communication | Python, Paho MQTT |
| Broker de messages | Eclipse Mosquitto (port **1884**) |
| Préparation et stockage | Pandas, NumPy, openpyxl, PyArrow ; JSONL et Parquet |
| Détection | scikit-learn, joblib |
| Business Intelligence | Power BI Desktop (usage local, Windows) |

Aucun service cloud, aucune base de données, aucun capteur physique. Les versions exactes
sont figées dans [`requirements.txt`](requirements.txt).

---

## 6. Installation

Prérequis : Windows (pour Power BI Desktop), Python 3.13, [Mosquitto](https://mosquitto.org/download/)
avec `mosquitto_pub` / `mosquitto_sub`, [Power BI Desktop](https://learn.microsoft.com/fr-fr/power-bi/fundamentals/desktop-get-the-desktop).

### Installation automatique (recommandée)

Double-cliquer sur **`installer.bat`** à la racine du projet. Il installe avec `winget` ce qui
manque (Python 3.13, Mosquitto, Power BI Desktop), recrée `env\` si le dossier a été copié
d'un autre poste (un environnement Python ne se déplace pas), installe `requirements.txt`,
crée `config\config.json`, puis lance `scripts\outils\preparer_poste.py`, qui :

- écrit le dossier du projet dans le paramètre Power BI `DossierProjet` (Power BI fermé) ;
- vérifie la présence des CSV sources, des modèles figés et des exports Gold ;
- remet si besoin les fins de ligne Windows des modèles JSON, sur lesquelles leurs empreintes
  ont été calculées, puis vérifie que les modèles se chargent comme dans le subscriber.

Au premier lancement de `mosquitto.exe -p 1884`, accepter l'accès réseau demandé par le
pare-feu Windows.

### Installation manuelle

```powershell
# 1. Environnement Python isolé (pas besoin de l'activer)
python -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configuration locale : copier l'exemple puis adapter les chemins si besoin
Copy-Item config\config.example.json config\config.json

# 3. Déposer les trois CSV Olist dans source\
```

> Sous Linux ou macOS : `python3 -m venv env` puis remplacer `.\env\Scripts\python.exe`
> par `env/bin/python`.

### Premier essai MQTT

Trois terminaux PowerShell, placés dans le dossier d'installation de Mosquitto :

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1884 -v                                                # terminal 1 : broker
.\mosquitto_sub.exe -h 127.0.0.1 -p 1884 -t business/test -v              # terminal 2 : réception
.\mosquitto_pub.exe -h 127.0.0.1 -p 1884 -t business/test -m "bonjour"    # terminal 3 : publication
```

Le terminal de réception doit afficher `business/test bonjour`.

| Problème | Contrôle |
| --- | --- |
| Commande introuvable | Vérifier le dossier et les exécutables installés |
| Connexion refusée | Vérifier que le broker tourne sur le bon port |
| Aucun message reçu | Comparer les topics ; s'abonner avant de publier |
| Port occupé | Choisir un port libre et le modifier partout (dans `config.json`) |

---

## 7. Ordre de lancement

Tous les scripts lisent `config/config.json` ; aucun chemin, port, topic, graine ou seuil
n'est codé en dur.

```powershell
# Hors ligne, une seule fois
.\env\Scripts\python.exe scripts\00_profile_sources.py --config config\config.json
.\env\Scripts\python.exe scripts\01_prepare_orders.py --config config\config.json
.\env\Scripts\python.exe scripts\02_split_periods.py --config config\config.json
.\env\Scripts\python.exe scripts\03_fit_stat_rule.py --config config\config.json
.\env\Scripts\python.exe scripts\04_fit_iforest.py --config config\config.json
.\env\Scripts\python.exe scripts\05_calibrate_thresholds.py --config config\config.json

# Flux : terminal 1 = broker (voir ci-dessus), terminal 2 = subscriber, terminal 3 = publisher
.\env\Scripts\python.exe scripts\07_subscriber.py --config config\config.json
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --to-date 2018-08-26

# Exports Power BI et contrôles
.\env\Scripts\python.exe scripts\08_export_gold.py --config config\config.json
.\env\Scripts\python.exe scripts\run_checks.py --config config\config.json
```

Tests de robustesse du flux (avec un `run_id` de test, distinct du rejeu principal) :

```powershell
# Parcours complet + doublon de transport + messages invalides
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id test_parcours --from-date 2017-06-01 --limit 200 --rate 50 --duplicate-every 50 --send-invalid
# Coupure : arrêter le subscriber (Ctrl+C), publier, relancer le subscriber, comparer les bilans de results\
```

Évaluation (scénario injecté, mesures du pipeline) :

```powershell
.\env\Scripts\python.exe scripts\09_inject_alterations.py --config config\config.json
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario injecte --run-id injecte_v1 --input work\orders_test_injecte.parquet
.\env\Scripts\python.exe scripts\10_evaluate.py --config config\config.json --run-id-injecte injecte_v1
.\env\Scripts\python.exe scripts\11_measure_pipeline.py --config config\config.json --run-id natif_v1 --scenario natif

# Lot de démonstration (devant l'enseignant), puis Actualiser dans Power BI
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --from-date 2018-08-27 --rate 20
```

> Cette section est tenue à jour au fil de l'écriture des scripts (voir l'état d'avancement).

Documentation PDF (une fiche par étape + dossier complet dans `docs/pdf/`) :

```powershell
.\env\Scripts\python.exe scripts\outils\docs_vers_pdf.py
```

---

## 8. Organisation du dépôt

```
.
├── README.md                    ce fichier
├── requirements.txt             versions figées
├── config/
│   └── config.example.json      paramètres (copier en config.json, non versionné)
├── source/                      3 CSV Olist, jamais modifiés, non versionnés
├── work/                        tables intermédiaires hors ligne (non versionné)
├── scripts/
│   ├── 00_profile_sources.py    profil des 3 CSV (lecture seule) → dictionnaire des données
│   ├── 01_prepare_orders.py     agrégation des articles + jointures → table commande
│   ├── 02_split_periods.py      découpage 60/20/20 + manifeste des périodes
│   ├── 03_fit_stat_rule.py      références statistiques par région
│   ├── 04_fit_iforest.py        Isolation Forest
│   ├── 05_calibrate_thresholds.py  seuils des deux méthodes sur validation
│   ├── 06_publisher.py          rejeu MQTT dans l'ordre des dates de livraison
│   ├── 07_subscriber.py         réception → Bronze → Silver → détection → Gold
│   ├── 08_export_gold.py        exports CSV pour Power BI + comparaison des méthodes
│   ├── 09_inject_alterations.py copie altérée du test + référence des injections
│   ├── 10_evaluate.py           sensibilité, charge, accord, croisement avec le retard
│   ├── 11_measure_pipeline.py   débit, latence médiane et 95e percentile
│   ├── run_checks.py            contrôles transverses automatiques
│   ├── make_archive.py          archive ZIP de remise
│   ├── common/                  config, features, quality, detectors, lake_io
│   └── outils/                  documentation Markdown → PDF, thème et fonds Power BI
├── datalake/                    bronze/ silver/ gold/ (non versionné, sauf exports)
├── models/                      règle statistique, Isolation Forest, seuils, manifeste
├── quality/                     commandes hors rejeu, contrôles de jointure
├── reference/                   référence séparée des injections
├── samples/                     échantillon de chaque couche
├── results/                     évaluation, cas examinés, mesures du pipeline
├── docs/                        dictionnaire, conventions de calcul, mesures DAX, journal
│   ├── etapes/                  une fiche Markdown par étape réalisée
│   └── pdf/                     les mêmes documents en PDF + dossier_projet.pdf
├── powerbi/                     LivraisonsAtypiques.pbip (rapport + modèle), theme/
└── rapport/                     rapport final PDF (6 à 8 pages hors annexes)
```

---

## 9. Power BI

Ouvrir `powerbi\LivraisonsAtypiques.pbip` dans Power BI Desktop (format projet : rapport et
modèle enregistrés en fichiers texte, lisibles et versionnés).

**Sur un autre poste** : Accueil > Transformer les données > Gérer les paramètres, mettre dans
`DossierProjet` le chemin du dossier du projet, puis **Actualiser**. Le second paramètre,
`DebutLotDemo` (2018-08-27), sépare le rejeu principal du lot de démonstration.

Modèle en étoile alimenté par les exports de `datalake/gold/export/` :

- **FactCommandes** — une ligne par commande livrée du `run_id` natif retenu, modèle retenu ;
- **DimDateLivraison** — un jour par ligne (année, trimestre, mois, année-mois, période du
  découpage) ; relation un à plusieurs sur `delivered_date` ;
- **DimRegion** — un `customer_state` par ligne ; relation un à plusieurs sur `customer_state` ;
- **ComparaisonMethodes** — décisions des deux méthodes, reliée au fait par `order_id` ;
- **HorsRejeu** — commandes livrées sans date de livraison (effectifs de contrôle) ;
- **Mesures** — les 44 mesures DAX, en six dossiers.

Cinq pages, avec segments *période du découpage*, *région* et *jour de livraison* :

| Page | Question métier |
| --- | --- |
| **Qualité de service** | Où le service se dégrade-t-il ? Volumes, délais, ponctualité par mois et par région |
| **Frais et commandes à examiner** | Quels cas analyser en priorité ? Fret, ratio de fret, taux d'alertes, liste des commandes à examiner |
| **Fiche commande** (extraction) | Pourquoi cette commande est-elle signalée ? Ses valeurs face aux repères de sa région |
| **Méthodes et contrôles** | Les deux méthodes repèrent-elles les mêmes commandes ? Croisement descriptif avec le retard, effectifs de contrôle |
| **En direct : lot de démonstration** | Les commandes publiées pendant la démonstration, après **Actualiser** |

Trois dénominateurs à ne jamais confondre : **commandes livrées** (volumes), **commandes avec
dates réelle et estimée valides** (ponctualité), **commandes effectivement évaluées** (alertes).
Formules et vérification contre Python : [`docs/mesures_dax.md`](docs/mesures_dax.md).

---

## 10. État d'avancement

| Semaine | Tâche | État |
| --- | --- | --- |
| 1 | Mise en place du dépôt, arborescence, configuration, README | ✅ |
| 1 | Test Mosquitto `business/test` | ✅ |
| 1 | Dictionnaire des trois sources (`00_profile_sources.py`) | ✅ |
| 1 | `01_prepare_orders.py` + contrôles de jointure | ✅ |
| 1 | `02_split_periods.py` + manifeste des périodes | ✅ |
| 1 | `common/features.py` + conventions de calcul | ✅ |
| 2 | `common/quality.py`, publisher, subscriber (Bronze, Silver) | ✅ |
| 2 | Tests parcours, doublon, message invalide, coupure | ✅ |
| 2 | `03_fit_stat_rule.py` + `common/detectors.py` (règle statistique) | ✅ |
| 3 | `04_fit_iforest.py` (Isolation Forest) | ✅ |
| 3 | `05_calibrate_thresholds.py` : seuils figés (version `v1`) | ✅ |
| 3 | Détection dans le subscriber, couche Gold, export en ligne | ✅ |
| 3 | Rejeu principal `natif_v1`, export Gold, injections, évaluation, mesures du pipeline, `run_checks.py` | ✅ |
| 4 | Rapport Power BI (5 pages, 44 mesures vérifiées contre Python) | ✅ |
| 4 | Échantillons, README final, archive ZIP, répétition de la démo | ⬜ |

### Décisions prises

| Point ouvert | Décision | Clé de configuration |
| --- | --- | --- |
| Dispersion et combinaison de la règle statistique | Médiane et écart absolu médian ; maximum des deux écarts, borné à 0 | — |
| Effectif minimal par région | 30 commandes d'apprentissage | `detection.min_region_count` |
| Variables d'Isolation Forest | Valeur, fret, ratio (logarithme) et durée ; sans `n_items` | `detection.iforest` |
| Périmètre du rejeu natif | Toutes les commandes ; période dans la dimension date | — |
| Lot de démonstration | `natif_v1` jusqu'au 2018-08-26 ; suite publiée pendant la démonstration | `export.run_id` |
| Modèle retenu pour Power BI | Isolation Forest | `detection.retained_model` |
| Répartition des altérations | Moitié fret × 5, moitié livraison + 15 jours | — |

Chaque décision est consignée dans [`docs/journal.md`](docs/journal.md).

---

## 11. Limites connues

- Périodes partielles (2016–2018) et sélection des seules commandes livrées : la
  généralisation des conclusions est limitée.
- Aucune étiquette d'anomalie : la cible de 2 % est une **charge d'examen**, pas un taux réel.
- Une commande native non signalée n'est pas une commande certifiée normale.
- Les dates finales servent au diagnostic après livraison ; les présenter comme connues
  à la commande créerait une fuite pour une tâche de prévision.

---

## 12. Sources

- Données : Olist, *Brazilian E-Commerce Public Dataset by Olist*, Kaggle, licence CC BY-NC-SA 4.0 —
  <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>
- Mosquitto : <https://mosquitto.org/download/>
- Paho MQTT pour Python : <https://eclipse.dev/paho/clients/python/docs/>
- Isolation Forest : <https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html>
- Power BI Desktop : <https://learn.microsoft.com/fr-fr/power-bi/fundamentals/desktop-get-the-desktop>
- Modèle en étoile : <https://learn.microsoft.com/fr-fr/power-bi/guidance/star-schema>
