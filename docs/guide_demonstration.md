# Guide de la démonstration — Bronze, Silver, Gold et Power BI en direct

*Projet « Livraisons et commandes atypiques » · à garder ouvert pendant la soutenance*

Durée visée : 10 minutes de démonstration, puis 5 minutes de questions. Toutes les commandes
se lancent depuis `D:\Projet\olist-mqtt-datalake-powerbi`, sauf celles du broker (dossier de
Mosquitto). Sur un autre poste, remplacer ce chemin et mettre à jour le paramètre
`DossierProjet` dans Power BI.

## 1. État de départ (vérifié le 2026-12-11)

| Couche | Rejeu principal `natif_v1` (livraisons jusqu'au 2018-08-26) |
| --- | --- |
| Bronze | 94 810 réceptions dans `events.jsonl` |
| Silver | 94 810 lignes, une par `event_id` |
| Gold | 94 810 lignes, dont 1 323 commandes à examiner (Isolation Forest) |
| Exports | `fact_commandes.csv`, dimensions, comparaison des méthodes |
| Contrôles | 29 sur 29 réussis (`results/controles.json`) |

Le **lot de démonstration** n'est pas encore publié : 1 660 commandes livrées du 2018-08-27 au
2018-10-17. C'est lui qui arrive en direct devant l'enseignant.

## 2. La veille

**a) Sauvegarde du dossier**, pour revenir en arrière en cas de problème :

```powershell
Copy-Item -Recurse "D:\Projet\olist-mqtt-datalake-powerbi" "D:\Projet\sauvegarde_avant_demo"
```

**b) Répétition sans consommer le lot.** Seul le `run_id` `natif_v1` alimente Power BI : un
autre `run_id` écrit dans ses propres dossiers et ne change rien au rapport. Lancer le broker et
le subscriber (étapes 1 et 2 ci-dessous), puis :

```powershell
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id repetition_1 --from-date 2018-08-27 --limit 50 --rate 10
```

Ctrl+C dans le subscriber, puis :

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche gold --run-id repetition_1
```

Fermer ensuite tous les terminaux, **broker compris** : le jour de la démonstration, on repart
d'un broker neuf.

**c) Entraînement à la lecture des couches** (lecture seule, sans risque) avec une commande
déjà présente partout, `a6a5d5673d42186a8b8b94ad29b59897` :

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id natif_v1 --order-id a6a5d5673d42186a8b8b94ad29b59897
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id natif_v1 --order-id a6a5d5673d42186a8b8b94ad29b59897
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche gold --run-id natif_v1 --order-id a6a5d5673d42186a8b8b94ad29b59897
```

## 3. Avant d'appeler l'enseignant

- Windows Terminal avec quatre onglets (`Ctrl+Shift+T`).
- Power BI Desktop ouvert sur `powerbi\LivraisonsAtypiques.pbip`, page **En direct** (vide :
  c'est voulu).
- L'Explorateur Windows ouvert sur le dossier `datalake`.

## 4. Le déroulé

### Étape 1 — Terminal 1 : le broker

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1884 -v
```

On voit : `Opening ipv4 listen socket on port 1884`.

> « Mosquitto est le broker MQTT. Port 1884 pour éviter le service Windows sur 1883 ; `-v`
> affiche chaque connexion et chaque message. »

### Étape 2 — Terminal 2 : le subscriber

```powershell
cd D:\Projet\olist-mqtt-datalake-powerbi
.\env\Scripts\python.exe scripts\07_subscriber.py --config config\config.json
```

On voit :

- `Détecteurs chargés : version v1, seuils …`
- `Export Power BI en ligne : run_id natif_v1, modèle iforest -> …fact_commandes.csv`
- `Connecté … abonnement à business/livraisons en QoS 1`
- `En attente de messages ; écriture par lots toutes les 5 s`

> « Il charge les deux modèles et les seuils figés, et refuse de démarrer si un modèle a
> changé. Il ne lit jamais les CSV sources : il ne connaît que les messages reçus. »

### Étape 3 — Terminal 4 : l'observateur (facultatif, très visuel)

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto_sub.exe -h 127.0.0.1 -p 1884 -t business/livraisons -v
```

> « Un deuxième abonné, indépendant, qui affiche le JSON de chaque commande. »

### Étape 4 — Terminal 3 : publication du lot de démonstration

```powershell
cd D:\Projet\olist-mqtt-datalake-powerbi
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --from-date 2018-08-27 --rate 20
```

Environ 1 minute 30 (1 660 commandes à 20 par seconde). Pendant ce temps :

| Terminal | Ce qu'on montre |
| --- | --- |
| 1 — Broker | `Received PUBLISH from …` puis `Sending PUBLISH to subscriber_livraisons` |
| 4 — Observateur | Le JSON de chaque commande : `event_id`, dates, région, montants |
| 2 — Subscriber | À la première réception : `Reprise : 94810 event_id déjà présents dans Silver` ; puis toutes les 5 s une ligne `Lot N : recus …, rejetes 0, doublons 0, ecrits_silver …, eligibles …, evalues …, signales_stat …, signales_iforest …, ajoutes_export …` |

> « Même `run_id` que le rejeu principal, arrêté au 26/08 : ce lot est la suite de l'histoire.
> QoS 1 : livraison au moins une fois, donc les doublons sont possibles et Silver les écarte. »

Quand le publisher affiche `Émis : 1660 commandes … confirmés : 1660/1660`, attendre 5 secondes,
puis **Ctrl+C dans le terminal 2** : le subscriber vide sa file, écrit le dernier lot et son
bilan dans `results\subscriber_natif_v1.json`.

### Étape 5 — Bronze, Silver, Gold

**Dans l'Explorateur** : `datalake\bronze\scenario=natif\run_id=natif_v1`, puis `silver\…` et
`gold\…`.

> « Les dossiers sont rangés par scénario et par rejeu : natif et injecté ne se mélangent
> jamais. Bronze est un fichier texte en ajout ; Silver et Gold sont des fichiers Parquet, un
> par lot de 5 secondes. »

**Suivre une commande du lot** : la première publiée est `22df89b611e2a03b4957043cf949e51f`
(région SP, livrée le 2018-08-27). Elle n'existe dans les couches **qu'après** l'étape 4.

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id natif_v1 --order-id 22df89b611e2a03b4957043cf949e51f
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id natif_v1 --order-id 22df89b611e2a03b4957043cf949e51f
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche gold --run-id natif_v1 --order-id 22df89b611e2a03b4957043cf949e51f
```

| Couche | Ce qu'on montre |
| --- | --- |
| Bronze | Le message brut tel que reçu (`raw`), `received_at`, `topic`, `qos` |
| Silver | Les mêmes champs typés, plus `delivery_days`, `freight_ratio`, `is_late`, `late_days`, `quality_status` |
| Gold | Plus les deux scores, les deux seuils, les deux décisions, `model_version`, `evaluated`, `decided_at` |

> « Bronze garde tout, doublons compris ; Silver garde une réception par `event_id` ; Gold
> ajoute la décision. La latence se lit entre `published_at` et `decided_at`. »

### Étape 6 — Power BI

1. **Accueil > Actualiser** : la page **En direct** se remplit (commandes reçues, à examiner,
   par jour, par région, liste du lot).
2. Pages **Qualité de service** et **Frais et commandes à examiner** : segment **Période du
   découpage = test** pour montrer le taux d'alertes de la période jamais utilisée pour régler
   les modèles.
3. **Fiche commande** : sur la liste « Commandes à examiner » de la page Frais, clic droit sur
   une ligne > **Extraire** > Fiche commande (par exemple la première,
   `a6a5d5673d42186a8b8b94ad29b59897`).

> « Power BI importe un instantané : après chaque nouveau lot, on clique sur Actualiser. »

**À savoir** : pendant le direct, le subscriber ajoute les commandes du lot à
`fact_commandes.csv`, pas à `comparaison_methodes.csv`. Sur la fiche d'une commande **du lot**,
la règle statistique affiche donc « Non évaluée » et son score reste vide. Pour la démonstration de la fiche,
partir de la liste de la page Frais. Après la soutenance, `08_export_gold.py` reconstruit tous
les exports depuis Gold (section 7).

### Étape 7 — Si l'enseignant demande les doublons et les messages invalides

Relancer le subscriber (terminal 2), puis dans le terminal 3 :

```powershell
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id demo_robustesse --limit 100 --rate 20 --duplicate-every 25 --send-invalid
```

107 messages émis : 100 commandes, 4 doublons, 3 messages invalides. Ctrl+C dans le
subscriber, puis :

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche rejets --run-id demo_robustesse -n 3
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id demo_robustesse
```

> « Bronze garde les 104 réceptions valides, Silver 100 lignes, une par `event_id`. Les
> messages invalides sont rejetés avec un motif et le flux continue. »

Un message qui n'est pas du JSON n'a pas de `run_id` lisible : son rejet est rangé dans
`datalake\bronze\rejets\run_id=inconnu`.

## 5. À ne pas faire pendant la soutenance

| À éviter | Pourquoi |
| --- | --- |
| Republier le lot sous `natif_v1` | Toutes les commandes seraient reconnues comme doublons : rien de nouveau n'apparaîtrait. Le lot ne se publie qu'une fois |
| Lancer `run_checks.py` en direct | Non encore exécuté avec le lot ajouté ; montrer plutôt `results\controles.json` (29 contrôles réussis) |
| Lancer le publisher avant le subscriber | Les premiers messages n'auraient pas de destinataire |
| Arrêter le broker avant le subscriber | Ordre d'arrêt : publisher (seul), subscriber (Ctrl+C), observateur, broker en dernier |

## 6. Les seuils, à expliquer à l'oral

**Un score par méthode, croissant avec le caractère inhabituel.**

| Méthode | Ce que mesure le score | Seuil figé (`v1`) |
| --- | --- | --- |
| Isolation Forest (retenu) | Facilité à isoler la commande des autres (valeur, fret, ratio de fret, durée) : une commande atypique s'isole en peu de coupes | 0,6399 |
| Règle statistique (comparaison) | Écart de la durée et du ratio de fret à la médiane de la région, en écarts robustes ; score = le plus grand des deux | 7,05 |

Décision : **score supérieur au seuil = commande à examiner.**

**Comment le seuil a été fixé.** Budget d'alertes de 2 % (`detection.alert_budget`) : la
capacité d'examen visée. Le seuil est le 98e percentile des scores des commandes de
**validation** : sur cette période, 384 commandes signalées par chaque méthode (2,00 %), dont
128 en commun.

| Période | Rôle | Pourquoi |
| --- | --- | --- |
| Apprentissage (60 %) | Construire les modèles et les références par région | Les modèles connaissent ces commandes : scores trop optimistes (98e percentile 0,618 et 6,27) |
| Validation (20 %) | Régler les seuils | Commandes postérieures, jamais vues par les modèles |
| Test (20 %) | Bilan final seulement | Rien n'y a été réglé : le bilan est honnête |

**Figés.** Calculés le 2026-12-10, version `v1`, avant toute lecture du test. Les modèles ont
une empreinte SHA-256 vérifiée par le subscriber à chaque démarrage ; `run_checks.py` contrôle
que les seuils sont antérieurs aux résultats sur le test.

**Sur le test.** 1,53 % de commandes signalées par Isolation Forest, 1,34 % par la règle : sous
le budget, parce que le test s'écarte moins des habitudes que la validation. Aucun
recalibrage : régler après avoir vu le test rendrait le bilan trompeur. Même chose pour la
limite constatée : un retard ajouté de 15 jours est peu repéré (4 commandes sur 97, soit 4,1 %
avec Isolation Forest), car des durées de 20 jours et plus sont courantes au Brésil.

**La commande `a6a5d5673d42186a8b8b94ad29b59897`, en exemple.**

| | Valeur | Seuil ou repère | Lecture |
| --- | --- | --- | --- |
| Score Isolation Forest | 0,7428 | 0,6399 | Commande à examiner |
| Score de la règle statistique | 12,98 | 7,05 | Signalée aussi : les deux méthodes concordent |
| Durée de livraison | 66,7 jours | médiane de SP : 7,2 jours | Durée très au-dessus de sa région |
| Ratio de fret | 38,6 % (347,56 / 899,80) | ratio de SP : 13,8 % | Fret élevé pour la valeur |
| Retard | 31 jours | — | Indicateur métier, pas une étiquette du modèle |

> « Les modèles ont appris sur l'apprentissage, les seuils ont été réglés sur la validation pour
> 2 % d'alertes puis figés, le test n'a servi qu'au bilan. Une alerte désigne un profil
> atypique à examiner, pas une faute. »

## 7. Après la soutenance

```powershell
# Reconstruit tous les exports depuis Gold, lot compris (comparaison des méthodes incluse)
.\env\Scripts\python.exe scripts\08_export_gold.py --config config\config.json
# Contrôles et nouvelles valeurs de référence
.\env\Scripts\python.exe scripts\run_checks.py --config config\config.json
```

Puis **Actualiser** dans Power BI. En cas de problème : restaurer le dossier
`D:\Projet\sauvegarde_avant_demo`. Les erreurs courantes (port occupé, subscriber qui ne reçoit
rien, `run_id` déjà utilisé) sont traitées dans `docs/guide_terminaux.md`.

## Points clés

- **Un seul lot en direct, publié une fois** sous `natif_v1` ; les répétitions utilisent un
  autre `run_id`, sans effet sur le rapport.
- **Ordre de lancement : broker, subscriber, observateur, publisher** ; ordre d'arrêt inverse,
  broker en dernier.
- **Une commande se suit de Bronze à Gold** avec `lire_couche.py --order-id` : message brut,
  puis données typées et variables, puis scores et décision.
- **Seuils réglés sur la validation pour 2 % d'alertes, puis figés** ; le test sert au bilan.
- **Power BI se met à jour par Actualiser** : il lit un instantané des exports.
