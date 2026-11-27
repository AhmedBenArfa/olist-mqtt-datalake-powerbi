# Journal du projet

Une entrée par tâche : date, tâche, décision, difficulté.

| Date | Tâche | Décision | Difficulté |
| --- | --- | --- | --- |
| 2026-11-27 | Mise en place du dépôt : Git, arborescence, `.gitignore`, `config.example.json`, environnement Python, `requirements.txt`, README | Configuration en un seul fichier JSON (pas de dépendance YAML). Graine fixée à 42. `detection.min_region_count`, `detection.retained_model` et `export.run_id` laissés à `null` en attendant les décisions. Paho MQTT figé en 2.2.0 : le client utilisera `mqtt.CallbackAPIVersion.VERSION2`. | — |
| 2026-11-27 | Installation de Mosquitto 2.1.4 et premier échange MQTT sur `business/test` (port 1884) | Broker lancé à la main en mode `-v`. Le service Windows installé par défaut écoute sur 1883 : il est laissé tel quel, le projet utilise 1884. | Mosquitto absent au départ : installé via winget (paquet officiel Eclipse). Test réussi : le terminal de réception affiche `business/test bonjour`. |
| 2026-11-27 | Téléchargement des données Olist | Archive officielle Kaggle (version 2 du 2021-10-01, licence CC BY-NC-SA 4.0) ; seuls les 3 CSV utiles sont extraits dans `source/`, sans modification. Empreintes SHA-256 consignées dans le dictionnaire. Push automatique vers GitHub après chaque commit, à la demande d'Ahmed. | — |
| 2026-11-27 | Lecture des sources : `00_profile_sources.py`, `common/config.py`, dictionnaire des données | Profil chiffré écrit dans `quality/profil_sources.json` ; clés uniques dans les trois tables. Constat : `order_items` est au grain article, sans colonne quantité (deux unités du même produit = deux lignes) ; 9 803 commandes ont plusieurs lignes, jusqu'à 21. Décision confirmée : agréger par `order_id` avant toute jointure, le publisher émet un message par commande complète (96 470 messages au lieu de 110 189 lignes d'articles sur le périmètre). | Unité monétaire non indiquée dans les métadonnées Kaggle : à vérifier sur la page source avant de la nommer. |
| 2026-11-27 | Documentation PDF de chaque étape | Fiches Markdown dans `docs/etapes/`, converties en PDF dans `docs/pdf/` par `scripts/outils/docs_vers_pdf.py` (bibliothèque standard + navigateur Edge déjà installé, aucune dépendance ajoutée) ; `dossier_projet.pdf` réunit toutes les fiches. | — |
| 2026-11-27 | Table commande : `01_prepare_orders.py` | Agrégation des articles par `order_id` puis jointures gauches avec `validate="one_to_one"` (articles) et `validate="many_to_one"` (clients). `n_items` en entier nullable : vide si aucun article, jamais 0 inventé. Résultat : 96 470 commandes rejouables, 8 hors rejeu (`date_livraison_absente`), 13 contrôles réussis, sortie identique d'une exécution à l'autre. | Démonstration du risque : une jointure directe des articles donnerait 113 425 lignes pour 99 441 commandes ; le paramètre `validate` la bloque. |
| 2026-11-27 | `common/features.py` et `02_split_periods.py` | Une seule source de calcul pour durée, ratio, jour calendaire et retard. Coupures au jour le plus proche de 60 % puis 80 % cumulés : apprentissage 57 917 (jusqu'au 2018-03-20), validation 19 168 (jusqu'au 2018-06-07), test 19 385 (jusqu'au 2018-10-17). 6 contrôles OK, sortie identique à chaque exécution. | Recommandation pour le point ouvert n°1 : rejouer toutes les commandes, évaluer sur le test seul (décision à confirmer). |
| 2026-11-27 | `common/quality.py` : contrat du message, rejets, statuts | `event_id = run_id:order_id`. `scenario` ajouté aux champs obligatoires (nécessaire pour ranger natif et injecté séparément) ; `run_id` filtré car il sert de nom de dossier. `sans_article` testé avant `montant_non_fini`. 17 cas de test conformes. | — |
| 2026-11-27 | `06_publisher.py`, `07_subscriber.py`, `common/lake_io.py` : Bronze, rejets, Silver | Callback réduit au dépôt dans une file ; lots de 5 s ; session persistante ; reprise par relecture des `event_id` de Silver ; option `--duration` pour les tests automatiques. Tests réussis : parcours (207 = 200 + 4 doublons + 3 rejets), coupure (300/300 reçus après relance), reprise (200 doublons reconnus). | Acquittement automatique de Paho : perte possible de moins de 5 s de messages en cas d'arrêt brutal (l'acquittement manuel limiterait le débit à 20 messages en vol). Mosquitto garde au plus 1 000 messages pour un client déconnecté (réglage par défaut). Rejeu principal reporté après le gel des seuils pour que Gold soit produit en ligne. |

## Décisions sur les points ouverts

| N° | Point ouvert | Décision | Date | Justification |
| --- | --- | --- | --- | --- |
| 1 | Périmètre du rejeu natif pour Power BI | à décider | | |
| 2 | Nouveau lot de la démonstration | à décider | | |
| 3 | Mesure de dispersion et combinaison des écarts | Médiane et écart absolu médian ; écart = (valeur − médiane) / (1,4826 × écart absolu médian) ; score = maximum des écarts de durée et de ratio de fret, borné à 0 par le bas | 2026-11-27 | Résiste aux valeurs extrêmes (quelques livraisons très longues ne faussent pas la référence), contrairement à moyenne et écart-type |
| 4 | Effectif minimal par région | à décider | | |
| 5 | Transformations et hyperparamètres d'Isolation Forest | à décider | | |
| 6 | Modèle retenu pour l'export principal | à décider | | |
| 7 | Altération par commande injectée | à décider | | |
