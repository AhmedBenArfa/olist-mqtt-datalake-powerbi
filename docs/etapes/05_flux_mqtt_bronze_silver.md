# Étape 5 — Flux MQTT : publisher, subscriber, Bronze et Silver

*Projet « Livraisons et commandes atypiques » · 2026-11-27*

## Objectif

Faire **réellement passer les commandes par Mosquitto** et les conserver dans les deux
premières couches du Data Lake :

```
work/orders_split.parquet -> 06_publisher -> Mosquitto (1884) -> 07_subscriber -> Bronze -> Silver
     (hors ligne)            1 message/commande   business/livraisons    lots de 5 s
```

Gold (scores et décisions) viendra quand les détecteurs seront entraînés et leurs seuils
figés (semaine 3).

## 1. Organisation du Data Lake (`scripts/common/lake_io.py`)

```
datalake/
├── bronze/scenario=natif/run_id=<r>/events.jsonl        toutes les réceptions, telles quelles
├── bronze/rejets/run_id=<r>/rejets.jsonl                messages rejetés + motif
└── silver/scenario=natif/run_id=<r>/part-<heure>-<lot>.parquet   une ligne par event_id
```

- **Partition par scénario et par rejeu** : natif et injecté ne se mélangent jamais, et
  chaque rejeu est isolé.
- **Bronze en JSONL** : une ligne JSON par message reçu, en mode **ajout**. Chaque ligne
  contient `received_at` (heure de réception UTC), `topic`, `qos` et `raw` (le texte exact
  reçu).
- **Silver en Parquet** : un nouveau fichier `part-*.parquet` par lot. On **ajoute** des
  fichiers, on ne réécrit jamais l'historique.

| Fonction | Rôle |
| --- | --- |
| `partition_dir()` | Chemin `couche/scenario=…/run_id=…` |
| `bronze_events_path()`, `rejects_path()` | Chemins des fichiers JSONL |
| `append_jsonl()` | Ajoute des lignes à la fin d'un fichier (mode `"a"`) |
| `write_part()` | Écrit un lot dans un nouveau Parquet au nom unique (heure UTC + numéro de lot) |
| `read_event_ids()` | Relit les `event_id` déjà en Silver (reprise après arrêt) |
| `read_partition()` | Relit toute une partition (pour les contrôles) |

## 2. Le publisher (`scripts/06_publisher.py`)

```powershell
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id <run_id>
```

| Option | Rôle |
| --- | --- |
| `--scenario`, `--run-id` | Obligatoires ; `natif` ou `injecte` ; `run_id` en lettres, chiffres, `-`, `_` |
| `--input` | Table à rejouer (défaut `work/orders_split.parquet`) |
| `--from-date`, `--to-date` | Jours de livraison rejoués, bornes incluses |
| `--limit` | Nombre maximal de commandes |
| `--rate` | Messages par seconde (défaut 200, configuration) |
| `--duplicate-every N` | Test : republie un message sur N **à l'identique** |
| `--send-invalid` | Test : envoie 3 messages invalides au début |

Déroulement :

1. **`select_orders()`** trie par date de livraison puis `order_id` (l'ordre réel des
   livraisons) et applique les filtres.
2. **`connect()`** crée le client Paho en API de rappels version 2 (obligatoire depuis
   Paho 2.0) et démarre la boucle réseau en arrière-plan (`loop_start`).
3. Pour chaque commande, **`build_message()`** construit le JSON du contrat. `published_at`
   est pris **au moment de l'envoi**.
4. **Cadence** : la commande n° k part au plus tôt k / cadence secondes après le début. Le
   calcul se fait depuis le départ, donc les petits retards ne s'accumulent pas.
5. Publication en **QoS 1** sur `business/livraisons`.
6. À la fin, **`wait_for_publish()`** attend l'accusé de réception du broker pour chaque
   message, avant de fermer la connexion.
7. **`append_summary()`** ajoute un résumé à `results/publisher_<run_id>.json` : commandes
   émises, doublons, invalides, messages confirmés, dates historiques, durée, cadence observée.
   Un même `run_id` peut avoir plusieurs lots (lot de démonstration) : ils s'ajoutent à la
   liste au lieu de s'écraser.

## 3. Le subscriber (`scripts/07_subscriber.py`)

```powershell
.\env\Scripts\python.exe scripts\07_subscriber.py --config config\config.json
```

Il tourne **sans intervention** jusqu'à Ctrl+C. Il ne lit **jamais** `source/` ni `work/`.

### Réception : le minimum dans le callback

`on_message` fait une seule chose : déposer `(octets reçus, topic, qos, heure UTC)` dans une
**file** (`queue.Queue`). Le traitement lourd se fait ailleurs, par lots. Si on écrivait
sur le disque à chaque message, la réception ralentirait et le débit s'effondrerait.

### Session persistante

Le client a un **identifiant fixe** (`mqtt.subscriber_client_id`) et `clean_session=False`.
Le broker se souvient donc de l'abonnement : si le subscriber est arrêté, les messages QoS 1
qui lui sont destinés sont **gardés** par le broker et livrés à la reconnexion. À chaque
(re)connexion, `on_connect` se réabonne au topic.

### Le traitement d'un lot (`process_batch`) — toutes les 5 secondes

Pour chaque message de la file :

1. `extract_partition()` trouve son dossier (`scenario`, `run_id`, ou `inconnu`).
2. **Bronze** : le message est ajouté **tel que reçu**, doublons et messages invalides compris.
3. **Validation** : `parse_message()`. En cas de rejet, le message va dans
   `bronze/rejets/` avec son motif, et on passe au suivant ; le lot continue.
4. **Doublon** : si l'`event_id` a déjà été vu pour ce rejeu, il est compté mais pas
   gardé pour Silver.
5. Sinon l'`event_id` est mémorisé et la commande est gardée pour Silver.

Puis, pour chaque rejeu du lot : `records_to_frame()` → `add_delivery_features()` →
`assess_quality()` → un nouveau fichier Silver. Les compteurs (reçus, rejetés, doublons,
écrits en Silver, éligibles, non éligibles) sont affichés à chaque lot.

### Reprise après arrêt

À la première rencontre d'un rejeu, `RunState` relit les `event_id` déjà présents dans
Silver. Un subscriber relancé reconnaît donc comme doublons les commandes déjà enregistrées
lors d'une exécution précédente.

### Arrêt propre

Sur Ctrl+C (ou à la fin de `--duration N`, option réservée aux tests automatiques) : le
client se déconnecte, la file est vidée, le dernier lot est écrit, puis le bilan de la
session est ajouté à `results/subscriber_<run_id>.json`.

### Choix d'acquittement et limite connue

Paho acquitte un message QoS 1 dès sa réception. Le message est ensuite écrit au lot
suivant, moins de 5 s plus tard. Si le subscriber était **tué brutalement** (sans Ctrl+C),
les messages encore dans la file seraient perdus. L'acquittement manuel après écriture
éviterait cette perte, mais Mosquitto n'envoie par défaut que **20 messages non acquittés à
la fois** : le débit tomberait à quelques messages par seconde. Le choix retenu suit le
cahier des charges, et la limite est documentée. Autre limite du broker par défaut : il
garde au plus **1 000 messages** en attente pour un client déconnecté.

## 4. Les tests réalisés

Les trois tests utilisent des `run_id` de test (`test_parcours`, `test_coupure`), distincts
du futur rejeu principal, et passent par le broker lancé à la main sur le port 1884.

### Test 1 — Parcours complet, doublon de transport, message invalide

200 commandes livrées à partir du 2017-06-01, à 50 messages/s, `--duplicate-every 50`,
`--send-invalid`.

| Étape | Effectif |
| --- | --- |
| Émis par le publisher | 207 (200 commandes + 4 doublons + 3 invalides) |
| Confirmés par le broker | 207 / 207 |
| Reçus par le subscriber | 207 (206 dans `test_parcours`, 1 dans `inconnu`) |
| Rejetés avec motif | 3 |
| Doublons écartés de Silver | 4 |
| **Écrits en Silver** | **200**, 200 `event_id` distincts, tous éligibles |

**Bilan : 207 = 200 + 4 + 3.** Aucun message perdu ni compté deux fois.

Les trois rejets et leur motif :

| Message envoyé | Rangé dans | Motif |
| --- | --- | --- |
| `ceci n'est pas un message JSON` | `rejets/run_id=inconnu` | `json_illisible` |
| JSON sans `order_id` | `rejets/run_id=test_parcours` | `champ_obligatoire_absent:order_id` |
| `items_price_sum = "cent euros"` | `rejets/run_id=test_parcours` | `type_illisible:items_price_sum` |

**Suivi d'une commande dans les couches** — `test_parcours:3dfab3762e9575a44c3178ceea9823ed` :

| Couche | Ce qu'on trouve |
| --- | --- |
| Bronze | **2 lignes** (le doublon de transport), reçues à 0,15 ms d'intervalle, QoS 1, texte JSON complet |
| Silver | **1 ligne** : région ES, achat 2017-05-21 10:51:23, livraison 2017-06-01 14:50:07, promise 2017-06-21 ; valeur 64,99, fret 14,20, 1 article ; durée 11,17 jours ; ratio de fret 0,218 ; à l'heure (`is_late = 0`) ; `quality_status = ok` |

### Test 2 — Coupure du subscriber

1. Subscriber **arrêté** ; publication de 300 commandes (run `test_coupure`) : 300/300
   confirmées par le broker.
2. Relance du subscriber : le broker répond « session déjà présente : True ».
3. Les **300 commandes arrivent** et sont écrites en Silver. **Aucune perte.**

### Test 3 — Reprise et doublons entre deux exécutions

Les 200 commandes de `test_parcours` sont republiées après la relance. Le subscriber relit
d'abord les 200 `event_id` déjà en Silver, puis compte **200 doublons** (89 + 111 sur deux
lots) et **n'écrit rien en double**.

| Test du cahier des charges | État |
| --- | --- |
| Parcours complet dans les couches (Bronze → Silver ; Gold à venir) | Réussi |
| Doublon de transport | Réussi |
| Message invalide | Réussi |
| Coupure de connexion | Réussi |
| Montée en cadence (débit, latence) | À faire avec `11_measure_pipeline.py` |

## 5. Pourquoi le rejeu principal n'est pas encore lancé

Le rejeu natif complet (96 470 commandes, environ 8 minutes à 200 messages/s) sera lancé
**une fois les détecteurs entraînés et les seuils figés**. Ainsi, chaque commande est notée par
le subscriber **au moment de sa réception**, comme le demande l'énoncé, au lieu d'être
notée après coup.

## Points clés

- **Chemin d'un message.** Publisher → broker → `on_message` → file d'attente → lot de 5 s →
  Bronze → validation → Silver.
- **Callback minimal et écriture par lots.** Le callback se contente de déposer le message
  dans une file, ce qui laisse la réception rapide ; l'écriture sur disque est regroupée
  toutes les 5 secondes au lieu d'être faite à chaque message.
- **Session persistante.** Avec un identifiant client fixe et `clean_session=False`, le
  broker garde l'abonnement et les messages QoS 1 pendant un arrêt du subscriber : 300
  commandes publiées pendant une coupure ont toutes été reçues à la relance.
- **Doublons.** Un message dont l'`event_id` a déjà été vu est compté comme doublon et
  n'entre pas en Silver ; Bronze le conserve quand même, car il trace tout ce qui a été reçu.
- **Bilan équilibré.** 207 messages émis = 200 commandes conservées + 4 doublons écartés + 3
  messages rejetés avec motif.
- **Limites.** L'acquittement automatique expose à la perte de moins de 5 s de messages en cas
  d'arrêt brutal ; le broker garde au plus 1 000 messages pour un client déconnecté.
