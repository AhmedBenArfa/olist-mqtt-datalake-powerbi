# Étape 0 — Mise en place du projet

*Projet « Livraisons et commandes atypiques » · Master Business Analytics · 2026-11-27*

## Objectif

Préparer un poste et un dépôt de code prêts pour tout le projet : gestion de versions,
environnement Python isolé, broker MQTT fonctionnel et données sources téléchargées.
C'est le premier jalon de la semaine 1 : **les outils fonctionnent et un premier échange de
messages est réussi**.

## Ce qui a été fait

| Élément | Résultat |
| --- | --- |
| Dépôt Git | Branche `main`, dépôt privé sur GitHub, commits au nom d'Ahmed Ben Arfa |
| Garde-fou des messages de commit | Script `commit-msg` qui refuse les messages non conformes aux règles du projet |
| Arborescence | `config/`, `source/`, `scripts/`, `models/`, `quality/`, `reference/`, `samples/`, `results/`, `docs/`, `powerbi/`, `rapport/` |
| Configuration | `config/config.example.json` (versionné) copié en `config/config.json` (local) |
| Environnement Python | Dossier `env/` + versions figées dans `requirements.txt` |
| Broker MQTT | Mosquitto 2.1.4 installé, test `business/test` réussi sur le port 1884 |
| Données | Les 3 CSV Olist téléchargés dans `source/`, empreintes SHA-256 consignées |

## 1. Pourquoi un dépôt Git et un `.gitignore`

Git garde l'historique de chaque modification : on peut retrouver qui a changé quoi et
revenir en arrière. Le fichier `.gitignore` exclut ce qui ne doit pas être versionné :

| Exclu | Raison |
| --- | --- |
| `env/` | Environnement Python : se recrée avec `requirements.txt` |
| `source/*.csv` | Données Olist : volumineuses, téléchargeables depuis la source officielle |
| `work/`, `datalake/` | Fichiers produits par les scripts : se reconstruisent |
| `config/config.json` | Copie locale avec les chemins propres à chaque poste |

Convention des messages de commit : `type: description` en français, avec `feat`, `fix`,
`docs`, `refactor`, `test` ou `chore`. Un commit par tâche terminée et vérifiée.

## 2. Pourquoi un seul fichier de configuration

Aucun chemin, port, topic, graine ou seuil n'est écrit dans le code des scripts : tout est
lu dans `config/config.json`. Changer de port ou de dossier se fait en un seul endroit, et
un autre poste n'a qu'à adapter ce fichier.

| Clé | Valeur | Rôle |
| --- | --- | --- |
| `mqtt.host` / `mqtt.port` | `127.0.0.1` / `1884` | Adresse du broker (machine locale) |
| `mqtt.topic` | `business/livraisons` | Canal partagé par le publisher et le subscriber |
| `mqtt.qos` | `1` | Livraison « au moins une fois » : des doublons sont possibles |
| `replay.rate_per_second` | `200` | Cadence du rejeu |
| `lake.batch_seconds` | `5` | Écriture par lots toutes les 5 secondes |
| `split.*` | `0.6` / `0.2` / `0.2` | Découpage chronologique |
| `detection.alert_budget` | `0.02` | Environ 2 % de commandes signalées sur validation |
| `seed` | `42` | Graine unique pour tout tirage aléatoire (reproductibilité) |
| `injection.*` | `0.01` / `5` / `15` | Tests artificiels : 1 % des commandes, fret × 5 ou +15 jours |

Trois clés restent à `null` en attendant une décision : `detection.min_region_count`,
`detection.retained_model` et `export.run_id`.

Le format JSON a été préféré au YAML : Python le lit sans bibliothèque supplémentaire.

## 3. L'environnement Python

```powershell
python -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt
```

Un environnement isolé évite les conflits avec d'autres projets du poste, et
`requirements.txt` fige les versions pour que les trois membres du groupe obtiennent
exactement les mêmes résultats.

| Bibliothèque | Version | Usage |
| --- | --- | --- |
| paho-mqtt | 2.2.0 | Client MQTT du publisher et du subscriber |
| pandas | 3.1.1 | Lecture des CSV, agrégations, jointures |
| numpy | 2.5.5 | Calculs numériques |
| pyarrow | 26.0.1 | Écriture et lecture Parquet |
| scikit-learn | 1.9.1 | Isolation Forest |
| joblib | 1.6.0 | Sauvegarde du modèle |
| openpyxl | 3.1.5 | Lecture et écriture Excel si besoin |

Point d'attention : à partir de Paho MQTT 2.0, le client se crée avec
`mqtt.CallbackAPIVersion.VERSION2` et les fonctions de rappel ont une nouvelle signature.

## 4. Le broker Mosquitto

Un **broker** reçoit des messages et les distribue aux abonnés. **MQTT** est le protocole
d'échange. Le **topic** est le nom du canal. Mosquitto **transporte** les messages : il ne
calcule rien et ne remplace pas l'historique du Data Lake.

Mosquitto 2.1.4 a été installé avec le gestionnaire de paquets de Windows (paquet officiel
Eclipse). L'installation ajoute aussi un service Windows qui écoute sur le port 1883 ; le
projet utilise le port **1884** pour éviter ce conflit, comme le prévoit l'énoncé.

### Test réalisé (trois terminaux)

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1884 -v                                              # terminal 1 : broker
.\mosquitto_sub.exe -h 127.0.0.1 -p 1884 -t business/test -v            # terminal 2 : réception
.\mosquitto_pub.exe -h 127.0.0.1 -p 1884 -t business/test -m "bonjour"  # terminal 3 : publication
```

Résultat : le terminal 2 affiche `business/test bonjour`. **Test réussi.**

### Lecture du journal du broker

| Ligne du journal | Signification |
| --- | --- |
| `Opening ipv4 listen socket on port 1884` | Le broker écoute sur le port 1884 |
| `Starting in local only mode` | Sans fichier de configuration, seules les connexions de la machine locale sont acceptées |
| `New client connected ... (p4, c1, k60)` | Un client se connecte : protocole MQTT 3.1.1 (p4), session propre (c1), signe de vie toutes les 60 s (k60) |
| `Received SUBSCRIBE ... business/test (QoS 0)` | Le terminal 2 s'abonne au topic |
| `Received PUBLISH from ... 'business/test' (7 bytes)` | Le terminal 3 publie « bonjour » (7 octets) |
| `Sending PUBLISH to ...` | Le broker transmet le message à l'abonné |
| `Received DISCONNECT` | Le publieur se déconnecte après l'envoi |

Le test utilise une QoS 0 (« au plus une fois »). Le projet utilisera une **QoS 1** (« au
moins une fois ») : le broker garantit la livraison, mais un message peut arriver deux fois.
C'est pourquoi le Data Lake devra gérer les doublons.

## 5. Les données

Les trois CSV ont été téléchargés depuis la page officielle Kaggle (version 2 du
2021-10-01, licence CC BY-NC-SA 4.0) puis placés dans `source/` sans modification :

```powershell
curl.exe -L -o olist.zip https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce
tar -xf olist.zip -C source olist_orders_dataset.csv olist_order_items_dataset.csv olist_customers_dataset.csv
Remove-Item olist.zip
```

L'archive contient neuf fichiers ; seuls les trois exigés par l'énoncé sont extraits. Une
empreinte SHA-256 de chaque fichier est consignée dans le dictionnaire des données : si un
membre du groupe obtient la même empreinte, il travaille sur exactement la même copie.

## Le flux de données : un rejeu historique

Les CSV sont des fichiers statiques. Le projet en fait un **flux** en les rejouant : le
publisher envoie une commande livrée par message, dans l'ordre des dates de livraison et à
une cadence réglable ; le subscriber les reçoit au fil de l'eau et les traite par lots.
C'est un flux historique rejoué, pas une connexion active à Olist.

Deux horloges ne doivent jamais être confondues :

- `published_at` : heure **réelle** d'envoi (aujourd'hui), pour mesurer débit et latence ;
- `order_delivered_customer_date` : date **historique** (2016–2018), pour ordonner le rejeu
  et calculer les délais.

## Points clés

- **Broker, topic, publisher, subscriber.** Le publisher envoie des messages au broker sur un
  canal nommé (le topic) ; le broker les transmet à chaque abonné de ce canal. Le broker
  transporte les messages, il ne les transforme pas et ne les conserve pas durablement.
- **Port 1884.** L'installation de Mosquitto lance un service Windows sur le port standard
  1883 ; le projet utilise 1884 pour éviter tout conflit, comme le prévoit l'énoncé.
- **QoS 0 et QoS 1.** La QoS 0 envoie un message « au plus une fois » : il peut se perdre.
  La QoS 1 le garantit « au moins une fois » : il ne se perd pas, mais peut arriver en double.
  Le projet utilise la QoS 1 et gère donc les doublons dans le Data Lake.
- **Configuration centralisée et versions figées.** Tous les paramètres sont dans un seul
  fichier, et les versions des bibliothèques sont fixées : chaque poste obtient les mêmes
  résultats, et un changement de port ou de dossier se fait en un seul endroit.
- **Données hors dépôt.** Les CSV sont volumineux et soumis à licence ; ils se retéléchargent
  depuis la source officielle, et leur empreinte SHA-256 permet de vérifier la copie.
