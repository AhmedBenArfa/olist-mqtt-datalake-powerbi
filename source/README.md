# Dossier `source/`

Déposer ici, **sans les modifier ni les renommer**, les trois fichiers CSV du
*Brazilian E-Commerce Public Dataset by Olist* :

| Fichier attendu | Rôle |
| --- | --- |
| `olist_orders_dataset.csv` | Commandes, statut et dates (achat, livraison client, livraison estimée) |
| `olist_order_items_dataset.csv` | Articles, prix et frais de transport (agrégés par commande) |
| `olist_customers_dataset.csv` | Clé client et région `customer_state` |

- Source officielle : <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>
- Licence : CC BY-NC-SA 4.0 (usage pédagogique, citation d'Olist obligatoire)
- Les CSV ne sont pas versionnés (voir `.gitignore`). La version et la date de
  téléchargement sont consignées dans `docs/dictionnaire_donnees.md`.
