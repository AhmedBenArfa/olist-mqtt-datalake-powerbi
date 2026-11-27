# Dictionnaire des données

> À compléter à partir de la **lecture réelle** des trois CSV déposés dans `source/`.
> Aucun effectif ni taux n'est saisi à la main : tous les chiffres viennent d'une exécution.

## Provenance

| Élément | Valeur |
| --- | --- |
| Jeu de données | Brazilian E-Commerce Public Dataset by Olist |
| Page source | <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce> |
| Licence | CC BY-NC-SA 4.0 |
| Version téléchargée | Kaggle version 2, « Data Update 2021/10/01 » (mise à jour du 2021-10-01) |
| Date de téléchargement | 2026-11-27 |
| Archive téléchargée | `brazilian-ecommerce.zip`, 9 CSV, 44 717 580 octets ; seuls les 3 CSV ci-dessous sont extraits |

Empreintes SHA-256 des fichiers utilisés (pour vérifier qu'on travaille sur la même copie) :

| Fichier | Taille (octets) | SHA-256 |
| --- | --- | --- |
| `olist_orders_dataset.csv` | 17 654 914 | `8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf` |
| `olist_order_items_dataset.csv` | 15 438 671 | `0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279` |
| `olist_customers_dataset.csv` | 9 033 957 | `983a422239e1712ded753b3bf9ecf47dc73f144d306029dcfa99e70a226883d2` |
| Unité monétaire indiquée par la source | à compléter |

## `olist_orders_dataset.csv`

| Colonne | Type lu | Valeurs manquantes | Remarque |
| --- | --- | --- | --- |
| `order_id` | | | Unicité à vérifier |
| `customer_id` | | | |
| `order_status` | | | |
| `order_purchase_timestamp` | | | |
| `order_delivered_customer_date` | | | |
| `order_estimated_delivery_date` | | | |

Nombre de lignes : à compléter.

## `olist_order_items_dataset.csv`

| Colonne | Type lu | Valeurs manquantes | Remarque |
| --- | --- | --- | --- |
| `order_id` | | | Plusieurs lignes par commande possibles |
| `order_item_id` | | | |
| `price` | | | |
| `freight_value` | | | |

Nombre de lignes : à compléter.

## `olist_customers_dataset.csv`

| Colonne | Type lu | Valeurs manquantes | Remarque |
| --- | --- | --- | --- |
| `customer_id` | | | Unicité à vérifier |
| `customer_state` | | | |

Nombre de lignes : à compléter.

## Message MQTT (`business/livraisons`)

| Champ | Type | Origine | Règle |
| --- | --- | --- | --- |
| `event_id` | texte | calculé | Déterministe à partir de `run_id` et `order_id` |
| `run_id` | texte | argument | Identifie le rejeu |
| `scenario` | texte | argument | `natif` ou `injecte` |
| `order_id` | texte | orders | Clé de la commande |
| `published_at` | horodatage UTC ISO 8601 | horloge | Heure réelle d'émission |
| `order_purchase_timestamp` | horodatage | orders | Valeur d'origine |
| `order_delivered_customer_date` | horodatage | orders | Valeur d'origine ; ordonne le rejeu |
| `order_estimated_delivery_date` | horodatage ou nul | orders | Peut être absente |
| `customer_state` | texte ou nul | customers | Région client |
| `items_price_sum` | nombre ou nul | agrégat | Somme de `price` |
| `freight_sum` | nombre ou nul | agrégat | Somme de `freight_value` |
| `n_items` | entier ou nul | agrégat | Nombre d'articles |
