# Étape 1 — Lecture des sources et grain commande

*Projet « Livraisons et commandes atypiques » · 2026-11-27*

## Objectif

Lire réellement les trois CSV avant d'écrire la moindre transformation : noms et types des
colonnes, nombre de lignes, valeurs manquantes, unicité des clés, correspondance entre
tables. Ce constat fixe le **grain** du projet : une ligne = une commande livrée.

| Élément | Détail |
| --- | --- |
| Entrée | `source/olist_orders_dataset.csv`, `olist_order_items_dataset.csv`, `olist_customers_dataset.csv` |
| Script | `scripts/00_profile_sources.py` (lecture seule, ne transforme rien) |
| Sortie | `quality/profil_sources.json`, `docs/dictionnaire_donnees.md` |
| Contrôles bloquants | `order_id` unique dans orders ; `customer_id` unique dans customers ; pas de couple (`order_id`, `order_item_id`) répété |
| Règle | Aucun chiffre saisi à la main : tout vient de l'exécution du script |

```powershell
.\env\Scripts\python.exe scripts\00_profile_sources.py --config config\config.json
```

Résultat : **les trois contrôles d'unicité passent** ; aucune date ni aucun montant illisible.

## 1. Les chiffres clés

| Fichier | Lignes | Colonnes | Clé | Clé unique ? |
| --- | --- | --- | --- | --- |
| orders | 99 441 | 8 | `order_id` | oui |
| order_items | 112 650 | 7 | (`order_id`, `order_item_id`) | oui |
| customers | 99 441 | 5 | `customer_id` | oui |

| Périmètre | Commandes |
| --- | --- |
| Toutes les commandes | 99 441 |
| Livrées (`delivered`) | 96 478 |
| Livrées **avec** date de livraison client → rejouées dans le flux | **96 470** |
| Livrées **sans** date de livraison client → fichier de qualité hors rejeu | 8 |
| Livrées sans date promise | 0 |
| Livrées sans aucun article | 0 |

Observations utiles pour la suite :

- **Pas de valeur manquante** dans `price`, `freight_value` et `customer_state`.
- **Aucun prix nul ni négatif** (minimum 0,85). **383 lignes d'articles ont un fret de 0** :
  c'est une valeur réelle (livraison gratuite possible), on la garde telle quelle.
- La date promise est **toujours à minuit** : le retard se calcule donc sur les dates
  calendaires, sinon une livraison le jour promis serait comptée en retard.
- `customer_id` est propre à chaque commande : la jointure clients est « un à un ».
- 27 régions (`customer_state`), sigles des États brésiliens.
- L'unité monétaire n'est pas indiquée dans les métadonnées de la source : elle sera
  vérifiée sur la page Kaggle avant d'être nommée ; aucune conversion n'est faite.

Le détail colonne par colonne est dans le **dictionnaire des données**.

## 2. Le problème du grain : une ligne d'articles n'est pas une commande

Le fichier `order_items` contient **une ligne par article acheté**, pas une ligne par
commande. Il n'a **pas de colonne quantité** : si un client achète deux fois le même
produit, ce produit apparaît sur **deux lignes**, numérotées `order_item_id` = 1, 2, …

Image simple : un panier avec deux tomates et un yaourt n'est pas écrit « tomate × 2,
yaourt × 1 » mais sur trois lignes : tomate, tomate, yaourt.

### Exemple réel tiré des données

Commande `005d9a5423d47281ac463a968b3936fb` (livrée, région SP) :

| `order_item_id` | `product_id` (début) | `price` | `freight_value` |
| --- | --- | --- | --- |
| 1 | `fb7a100e…` | 49,99 | 18,12 |
| 2 | `4c3ae5db…` | 24,99 | 13,58 |
| 3 | `4c3ae5db…` (même produit) | 24,99 | 13,58 |

Trois lignes pour **une seule** commande, dont deux fois le même produit.

### Ce qui se passerait sans agrégation

| Approche | Messages publiés pour cette commande | Conséquence |
| --- | --- | --- |
| Joindre les lignes d'articles aux commandes | 3 | La commande est comptée 3 fois ; ses dates et sa région sont répétées ; les volumes et les durées moyennes sont faussés |
| **Agréger d'abord par `order_id`** | **1** | Une commande = une ligne = un message |

À l'échelle de la base : 9 803 commandes ont plusieurs lignes d'articles, jusqu'à 21 lignes
pour une seule commande. Sur le périmètre rejoué, sans agrégation, on publierait
**110 189** messages (un par ligne d'articles) au lieu de **96 470** (un par commande), et une
commande de 21 articles pèserait 21 fois dans les indicateurs.

### La règle retenue

L'agrégation est faite **une seule fois, hors ligne, avant toute jointure** (script 01) :

| Variable | Calcul | Pour l'exemple |
| --- | --- | --- |
| `items_price_sum` | somme de `price` | 49,99 + 24,99 + 24,99 = **99,97** |
| `freight_sum` | somme de `freight_value` | 18,12 + 13,58 + 13,58 = **45,28** |
| `n_items` | nombre de lignes d'articles (= nombre d'unités) | **3** |

Puis : commandes ← agrégat (par `order_id`), puis ← clients (par `customer_id`). On garde
les commandes `delivered` avec date de livraison. Le publisher lit cette table déjà
agrégée : **il publie une commande complète par message**, jamais un article.

Message correspondant (forme simplifiée) :

```json
{
  "order_id": "005d9a5423d47281ac463a968b3936fb",
  "order_purchase_timestamp": "2017-10-18 12:14:29",
  "order_delivered_customer_date": "2017-10-27 19:19:43",
  "order_estimated_delivery_date": "2017-11-17 00:00:00",
  "customer_state": "SP",
  "items_price_sum": 99.97,
  "freight_sum": 45.28,
  "n_items": 3
}
```

Contrôles prévus à l'étape 01 : nombre de lignes = nombre de `order_id` distincts avant et
après chaque jointure ; somme des prix et du fret identique entre les articles du périmètre
et la table commande.

### Ce qu'on ne fait pas

- Supprimer les lignes « en double » d'un même produit : ce sont de vrais articles achetés.
- Garder un seul vendeur par commande : une commande peut avoir plusieurs vendeurs, on
  n'utilise pas `seller_id`.
- Faire la moyenne des fret par article : le fret d'une commande est la **somme** du fret
  de ses articles.

## 3. Comment fonctionnent les scripts de cette étape

### `scripts/common/config.py` — la lecture de la configuration

Ce module est utilisé par **tous** les scripts du projet. Il contient deux fonctions.

| Fonction | Ce qu'elle fait |
| --- | --- |
| `load_config(chemin)` | Ouvre le fichier JSON, vérifie que toutes les clés obligatoires sont présentes (liste `REQUIRED_KEYS`), puis transforme chaque dossier de `paths` en chemin absolu calculé depuis la racine du projet |
| `source_file(config, nom)` | Renvoie le chemin complet d'un des trois CSV à partir de son nom logique (`orders`, `order_items`, `customers`) |

Pourquoi ces choix :

- **Vérifier les clés dès le départ** : si une clé manque, le script s'arrête tout de suite
  avec un message clair (« Clés absentes de la configuration : … ») au lieu d'échouer plus
  loin sur une erreur obscure.
- **Chemins calculés depuis la racine du projet** (`PROJECT_ROOT`) : le script fonctionne
  quel que soit le dossier depuis lequel on le lance.

### `scripts/00_profile_sources.py` — le profil des sources

Le script **lit sans rien transformer**. Déroulement de `main()` :

1. Lire les arguments (`--config`) avec `argparse`, puis la configuration.
2. Lire chaque CSV avec `read_raw()` : **toutes les colonnes en texte**. Ainsi on constate
   les valeurs exactement telles qu'elles sont dans le fichier, sans que pandas ne les
   convertisse en silence.
3. Calculer les indicateurs avec cinq fonctions :

| Fonction | Ce qu'elle mesure |
| --- | --- |
| `profile_columns()` | Pour chaque colonne : valeurs manquantes, valeurs distinctes. Pour les dates : tentative de conversion au format exact `AAAA-MM-JJ HH:MM:SS`, nombre de valeurs non convertibles, minimum, maximum. Pour les nombres : non convertibles, minimum, maximum, négatifs, zéros |
| `profile_orders()` | Unicité de `order_id`, répartition des statuts, périmètre livré avec et sans date |
| `profile_items_grain()` | Grain des articles : lignes par commande, produits répétés, absence de colonne quantité, numérotation 1…n continue, doublons de clé |
| `profile_customers()` | Unicité de `customer_id`, liste des régions |
| `profile_keys()` | Correspondance des clés entre les tables : articles sans commande, commandes sans article, commandes sans client |

4. Écrire le tout dans `quality/profil_sources.json`.
5. **Contrôles bloquants** : si `order_id` ou `customer_id` n'est pas unique, ou si un couple
   (`order_id`, `order_item_id`) est répété, le script renvoie le code de sortie 1. Sans clés
   uniques, aucune jointure fiable n'est possible.

Une valeur présente mais impossible à convertir est **comptée**, jamais remplacée : c'est
la règle « aucune valeur inventée » appliquée dès la lecture.

## Points clés

- **Grain des articles.** `order_items` contient une ligne par unité achetée, sans colonne
  quantité : la commande `005d9a54…` y occupe trois lignes, dont deux pour le même produit.
- **Agrégation avant jointure.** Regrouper les articles par `order_id` avant de les joindre
  aux commandes garantit une ligne par commande ; sinon chaque commande serait répétée autant
  de fois qu'elle a d'articles.
- **Effectifs du périmètre.** 96 478 commandes livrées, dont 96 470 avec une date de
  livraison client (rejouées) et 8 sans cette date (tracées hors rejeu, jamais complétées).
- **Fret nul.** 383 lignes d'articles ont un fret de 0 : c'est une valeur réelle (livraison
  offerte possible), conservée telle quelle.
- **Date promise à minuit.** Comme la date promise est toujours enregistrée à 00:00:00, le
  retard se calcule sur les jours calendaires ; sinon une livraison le jour promis serait
  comptée en retard.
