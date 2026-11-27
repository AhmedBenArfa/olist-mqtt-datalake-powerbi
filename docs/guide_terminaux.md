# Guide pratique — Lancer le broker et tester le flux

*Projet « Livraisons et commandes atypiques » · à garder sous la main pour la démonstration*

## Vue d'ensemble : trois (ou quatre) terminaux

| Terminal | Dossier | Rôle | Reste ouvert ? |
| --- | --- | --- | --- |
| 1 — Broker | `C:\Program Files\mosquitto` | Mosquitto reçoit et distribue les messages | Oui, tout le temps |
| 2 — Subscriber | `D:\Projet\olist-mqtt-datalake-powerbi` | Reçoit les commandes, écrit Bronze et Silver | Oui, jusqu'à Ctrl+C |
| 3 — Publisher | `D:\Projet\olist-mqtt-datalake-powerbi` | Envoie les commandes puis s'arrête seul | Non, il se termine |
| 4 — Observateur (facultatif) | `C:\Program Files\mosquitto` | Affiche les messages qui passent sur le topic | Oui, jusqu'à Ctrl+C |

**Ordre de lancement : 1 → 2 → (4) → 3.** Le subscriber doit être abonné **avant** que le
publisher envoie, sinon les tout premiers messages n'ont pas de destinataire.

**Ordre d'arrêt : 3 (seul) → 2 (Ctrl+C) → 4 (Ctrl+C) → 1 (Ctrl+C).** Le broker s'arrête en
dernier.

Dans Windows Terminal : `Ctrl+Shift+T` ouvre un nouvel onglet PowerShell.

## Terminal 1 — Le broker

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1884 -v
```

Ce qu'on doit voir :

```
Opening ipv4 listen socket on port 1884.
mosquitto version 2.1.4 running
```

`-p 1884` choisit le port (1883 est pris par le service Windows de Mosquitto) ; `-v` affiche
chaque connexion et chaque message. Ne pas fermer ce terminal.

**Si le message « Only one usage of each socket address » ou « Address already in use »
apparaît** : un broker tourne déjà sur 1884 (souvent un terminal oublié). Soit on utilise
celui-là, soit on le retrouve et on l'arrête :

```powershell
Get-NetTCPConnection -LocalPort 1884 -State Listen | Select-Object OwningProcess
Stop-Process -Id <numéro affiché>
```

## Terminal 2 — Le subscriber

```powershell
cd D:\Projet\olist-mqtt-datalake-powerbi
.\env\Scripts\python.exe scripts\07_subscriber.py --config config\config.json
```

Ce qu'on doit voir :

```
Connexion au broker 127.0.0.1:1884
Connecté (session déjà présente sur le broker : False) ; abonnement à business/livraisons en QoS 1
En attente de messages ; écriture par lots toutes les 5 s ; Ctrl+C pour arrêter
```

Dans le terminal 1, une ligne `New client connected ... as subscriber_livraisons` apparaît,
puis `Received SUBSCRIBE ... business/livraisons (QoS 1)`.

« Session déjà présente : True » est normal si le subscriber a déjà tourné avec ce broker :
le broker se souvient de son abonnement.

## Terminal 4 (facultatif) — Voir les messages passer

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto_sub.exe -h 127.0.0.1 -p 1884 -t business/livraisons -v
```

C'est un **deuxième** abonné, indépendant du subscriber Python : il affiche le JSON de chaque
commande. Pratique pour la démonstration, avec une cadence lente.

## Terminal 3 — Le publisher

```powershell
cd D:\Projet\olist-mqtt-datalake-powerbi
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id essai_1 --limit 50 --rate 5
```

50 commandes, 5 par seconde, donc environ 10 secondes. Le publisher s'arrête seul et affiche :

```
Émis : 50 commandes, 0 doublons, 0 invalides ; confirmés : 50/50 en 9.8 s
```

Ce qui se passe en même temps :

| Terminal | Ce qu'on voit |
| --- | --- |
| 1 — Broker | Des lignes `Received PUBLISH from publisher-essai_1` puis `Sending PUBLISH to subscriber_livraisons` |
| 4 — Observateur | Le JSON complet de chaque commande |
| 2 — Subscriber | Toutes les 5 s : `Lot 1 : recus 25, rejetes 0, doublons 0, ecrits_silver 25, eligibles 25, non_eligibles 0` |

Puis **Ctrl+C dans le terminal 2** : le subscriber vide sa file, écrit le dernier lot et
ajoute son bilan à `results\subscriber_essai_1.json`.

**Important** : chaque essai doit avoir **un nouveau `run_id`** (`essai_1`, `essai_2`, …).
Si on réutilise un `run_id`, le subscriber reconnaît les commandes déjà enregistrées et les
compte comme **doublons** : c'est le comportement voulu, pas une panne.

## Vérifier ce qui a été écrit

### Méthode simple : l'outil `lire_couche.py` (fonctionne dans cmd et PowerShell)

Depuis `D:\Projet\olist-mqtt-datalake-powerbi` :

```powershell
# Bronze : nombre de réceptions + la première, message mis en forme
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id essai_1

# Les 3 premières réceptions
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id essai_1 -n 3

# Les messages rejetés et leur motif
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche rejets --run-id essai_doublon -n 3

# Silver : nombre de lignes, statuts de qualité, première ligne
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id essai_1
```

**Suivre une commande d'une couche à l'autre** (démonstration) : ajouter `--order-id`.

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id test_parcours --order-id 3dfab3762e9575a44c3178ceea9823ed -n 5
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id test_parcours --order-id 3dfab3762e9575a44c3178ceea9823ed
```

Résultat sur cet exemple : **3 réceptions en Bronze** (le doublon de transport du test 1 et la
republication du test de reprise), **1 seule ligne en Silver**. Bronze garde tout, Silver
garde une réception par `event_id`.

### Lire une ligne Bronze

Chaque ligne de `events.jsonl` contient quatre champs :

| Champ | Sens |
| --- | --- |
| `received_at` | Heure **réelle** de réception par le subscriber (UTC) |
| `topic` | Canal MQTT : `business/livraisons` |
| `qos` | Niveau de service MQTT : 1 = au moins une fois |
| `raw` | Le message **exact** reçu, en texte. C'est le JSON du publisher, d'où les `\"` quand on regarde le fichier brut |

Comparer `published_at` (dans `raw`) et `received_at` donne le temps de transport.

### Méthode manuelle

Dans **cmd** (Invite de commandes) : `type "datalake\bronze\scenario=natif\run_id=essai_1\events.jsonl"`
affiche tout le fichier. Dans **PowerShell** :

```powershell
# Bronze : les 3 dernières réceptions, telles quelles
Get-Content "datalake\bronze\scenario=natif\run_id=essai_1\events.jsonl" -Tail 3 -Encoding UTF8

# Nombre de lignes en Bronze
(Get-Content "datalake\bronze\scenario=natif\run_id=essai_1\events.jsonl").Count

# Silver : nombre de lignes et première commande en détail
.\env\Scripts\python.exe -c "import pandas as pd, glob; df = pd.concat(pd.read_parquet(f) for f in glob.glob(r'datalake\silver\scenario=natif\run_id=essai_1\*.parquet')); print(len(df), 'lignes'); print(df.iloc[0])"

# Bilans du publisher et du subscriber
Get-Content results\publisher_essai_1.json -Encoding UTF8
Get-Content results\subscriber_essai_1.json -Encoding UTF8
```

Les fichiers Bronze (`.jsonl`) s'ouvrent aussi dans le Bloc-notes ou VS Code. Les fichiers
Silver (`.parquet`) sont binaires : on les lit avec Python.

## Les tests de robustesse, pas à pas

### Doublon de transport et messages invalides

Subscriber lancé (terminal 2), puis dans le terminal 3 :

```powershell
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id essai_doublon --limit 100 --rate 20 --duplicate-every 25 --send-invalid
```

Attendu : 107 messages émis (100 + 4 doublons + 3 invalides). Dans le subscriber, la somme
des lots donne `rejetes 3`, `doublons 4`, `ecrits_silver 100`. Les rejets et leurs motifs
sont dans `datalake\bronze\rejets\run_id=essai_doublon\rejets.jsonl` (2 messages) et
`datalake\bronze\rejets\run_id=inconnu\rejets.jsonl` (le texte non JSON, sans `run_id`
lisible).

### Coupure du subscriber

1. Subscriber lancé, puis **Ctrl+C** dans le terminal 2 pour l'arrêter.
2. Terminal 3, pendant que le subscriber est arrêté :
   ```powershell
   .\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id essai_coupure --limit 200 --rate 50
   ```
3. Relancer le subscriber (terminal 2). Il affiche « session déjà présente : True » et reçoit
   les 200 commandes gardées par le broker.
4. Comparer `results\publisher_essai_coupure.json` (émis) et
   `results\subscriber_essai_coupure.json` (reçus, écrits).

À savoir : le broker garde ces messages **en mémoire**. Si on arrête le broker lui-même
pendant la coupure, ils sont perdus. Il en garde au plus 1 000 par client déconnecté.

## Problèmes fréquents

| Symptôme | Cause probable | Solution |
| --- | --- | --- |
| `'Get-Content' n'est pas reconnu en tant que commande interne` | Le terminal est l'Invite de commandes (`cmd.exe`), pas PowerShell | Ouvrir un onglet Windows PowerShell, ou utiliser `type "chemin\fichier"` dans `cmd` |
| `ConnectionRefusedError` | Le broker n'est pas lancé, ou pas sur le port 1884 | Lancer le terminal 1 ; vérifier `mqtt.port` dans `config\config.json` |
| Le subscriber ne reçoit rien | Lancé après le publisher, ou topic différent | Lancer le subscriber d'abord ; topic `business/livraisons` partout |
| Tout est compté en doublons | `run_id` déjà utilisé | Prendre un nouveau `run_id` |
| `Configuration introuvable` | `config\config.json` absent | `Copy-Item config\config.example.json config\config.json` |
| `python` non reconnu | Mauvais interpréteur | Toujours utiliser `.\env\Scripts\python.exe` depuis le dossier du projet |
| Caractères accentués illisibles dans un fichier | Lecture sans UTF-8 | Ajouter `-Encoding UTF8` à `Get-Content` |
