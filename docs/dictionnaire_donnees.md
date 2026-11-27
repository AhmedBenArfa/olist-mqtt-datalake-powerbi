# Dictionnaire des données

> À compléter à partir de la **lecture réelle** des trois CSV déposés dans `source/`.
> Aucun effectif ni taux n'est saisi à la main : tous les chiffres viennent d'une exécution.

## Provenance

| Élément | Valeur |
| --- | --- |
| Jeu de données | Brazilian E-Commerce Public Dataset by Olist |
| Page source | <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce> |
| Licence | CC BY-NC-SA 4.0 |
| Version téléchargée | à compléter |
| Date de téléchargement | à compléter |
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
