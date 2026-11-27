# Dictionnaire des données

Tous les chiffres de ce document viennent de l'exécution de
`scripts/00_profile_sources.py` (sortie : `quality/profil_sources.json`, 2026-11-27).
Aucun effectif n'est saisi à la main.

## Provenance

| Élément | Valeur |
| --- | --- |
| Jeu de données | Brazilian E-Commerce Public Dataset by Olist |
| Page source | <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce> |
| Licence | CC BY-NC-SA 4.0 |
| Version téléchargée | Kaggle version 2, « Data Update 2021/10/01 » (mise à jour du 2021-10-01) |
| Date de téléchargement | 2026-11-27 |
| Archive téléchargée | `brazilian-ecommerce.zip`, 9 CSV, 44 717 580 octets ; seuls les 3 CSV ci-dessous sont extraits |
| Unité monétaire | **Non indiquée** dans les métadonnées Kaggle consultées. Commandes passées sur des places de marché brésiliennes : à confirmer sur la page Kaggle avant de nommer l'unité dans le rapport. Aucune conversion n'est appliquée. |
| Fuseau horaire | Non indiqué par la source. Horodatages conservés tels quels, sans conversion. |

Empreintes SHA-256 des fichiers utilisés (pour vérifier qu'on travaille sur la même copie) :

| Fichier | Taille (octets) | SHA-256 |
| --- | --- | --- |
| `olist_orders_dataset.csv` | 17 654 914 | `8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf` |
| `olist_order_items_dataset.csv` | 15 438 671 | `0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279` |
| `olist_customers_dataset.csv` | 9 033 957 | `983a422239e1712ded753b3bf9ecf47dc73f144d306029dcfa99e70a226883d2` |

Format commun aux trois fichiers : texte ASCII pur (donc lisible en UTF-8), sans BOM, séparateur virgule, point décimal, première
ligne d'en-tête, horodatages au format `AAAA-MM-JJ HH:MM:SS`.

---

## `olist_orders_dataset.csv` — une ligne par commande

**99 441 lignes, 8 colonnes. `order_id` unique (99 441 valeurs distinctes).**

| Colonne | Type | Manquants | Distincts | Min → Max | Utilisée |
| --- | --- | --- | --- | --- | --- |
| `order_id` | texte (identifiant 32 caractères) | 0 | 99 441 | | oui, clé |
| `customer_id` | texte | 0 | 99 441 | | oui, clé vers customers |
| `order_status` | texte | 0 | 8 | | oui, filtre `delivered` |
| `order_purchase_timestamp` | horodatage | 0 | 98 875 | 2016-09-04 21:15:19 → 2018-10-17 17:30:18 | oui |
| `order_approved_at` | horodatage | 160 (0,16 %) | 90 733 | 2016-09-15 → 2018-09-03 | non |
| `order_delivered_carrier_date` | horodatage | 1 783 (1,79 %) | 81 018 | 2016-10-08 → 2018-09-11 | non |
| `order_delivered_customer_date` | horodatage | 2 965 (2,98 %) | 95 664 | 2016-10-11 13:46:32 → 2018-10-17 13:22:46 | oui, ordonne le rejeu |
| `order_estimated_delivery_date` | horodatage (toujours à minuit) | 0 | 459 | 2016-09-30 → 2018-11-12 | oui, date promise |

Répartition des statuts :

| Statut | Commandes |
| --- | --- |
| `delivered` | 96 478 |
| `shipped` | 1 107 |
| `canceled` | 625 |
| `unavailable` | 609 |
| `invoiced` | 314 |
| `processing` | 301 |
| `created` | 5 |
| `approved` | 2 |

Périmètre du projet :

| Indicateur | Effectif |
| --- | --- |
| Commandes livrées (`delivered`) | 96 478 |
| … avec date de livraison client → **rejouées** | **96 470** |
| … sans date de livraison client → `quality/hors_rejeu.csv` | 8 |
| … sans date promise | 0 |
| Commandes non livrées mais avec une date de livraison client (hors périmètre) | 6 |

`order_estimated_delivery_date` est toujours enregistrée à minuit : c'est pourquoi le retard
se calcule sur les **dates calendaires** (une livraison le jour promis est à l'heure).

---

## `olist_order_items_dataset.csv` — une ligne par **article**

**112 650 lignes, 7 colonnes, 98 666 commandes distinctes.**

| Colonne | Type | Manquants | Distincts | Min → Max | Utilisée |
| --- | --- | --- | --- | --- | --- |
| `order_id` | texte | 0 | 98 666 | | oui, clé d'agrégation |
| `order_item_id` | entier (rang de l'article dans la commande) | 0 | 21 | 1 → 21 | oui, comptage |
| `product_id` | texte | 0 | 32 951 | | non |
| `seller_id` | texte | 0 | 3 095 | | **non** (plusieurs vendeurs possibles par commande) |
| `shipping_limit_date` | horodatage | 0 | 93 318 | 2016-09-19 → 2020-04-09 | non |
| `price` | nombre | 0 | 5 968 | 0,85 → 6 735,00 ; aucun négatif, aucun zéro | oui, somme |
| `freight_value` | nombre | 0 | 6 999 | 0,00 → 409,68 ; aucun négatif ; 383 lignes à 0 | oui, somme |

### Grain : pourquoi il faut agréger avant de joindre

Cette table **ne contient pas de colonne quantité**. Chaque unité achetée occupe sa propre
ligne, numérotée par `order_item_id` (1, 2, 3, …). Deux unités du même produit donnent donc
deux lignes avec le même `product_id`.

| Indicateur | Valeur |
| --- | --- |
| Commandes à une seule ligne | 88 863 |
| Commandes à plusieurs lignes | 9 803 |
| Nombre maximal de lignes pour une commande | 21 |
| Couples (commande, produit) présents sur plusieurs lignes | 7 088 |
| Numérotation `order_item_id` continue (1…n) dans chaque commande | oui |
| Couples (`order_id`, `order_item_id`) en double | 0 |

Répartition du nombre de lignes par commande :

| Lignes | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 20 | 21 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Commandes | 88 863 | 7 516 | 1 322 | 505 | 204 | 198 | 22 | 8 | 3 | 8 | 4 | 5 | 1 | 2 | 2 | 2 | 1 |

Joindre ces lignes directement aux commandes répéterait la commande (et ses dates) autant
de fois qu'elle a d'articles. On agrège donc d'abord par `order_id` :
`items_price_sum` = somme de `price`, `freight_sum` = somme de `freight_value`,
`n_items` = nombre de lignes (= nombre d'unités).

---

## `olist_customers_dataset.csv` — une ligne par `customer_id`

**99 441 lignes, 5 colonnes. `customer_id` unique.**

| Colonne | Type | Manquants | Distincts | Utilisée |
| --- | --- | --- | --- | --- |
| `customer_id` | texte | 0 | 99 441 | oui, clé de jointure |
| `customer_unique_id` | texte | 0 | 96 096 | non |
| `customer_zip_code_prefix` | texte (garder en texte : zéros initiaux) | 0 | 14 994 | non |
| `customer_city` | texte | 0 | 4 119 | non |
| `customer_state` | texte (sigle de l'État, 2 lettres) | 0 | 27 | oui, région client |

Les 27 régions présentes : AC, AL, AM, AP, BA, CE, DF, ES, GO, MA, MG, MS, MT, PA, PB, PE,
PI, PR, RJ, RN, RO, RR, RS, SC, SE, SP, TO.

`customer_id` est propre à une commande (une commande par `customer_id` au plus) ; une même
personne qui revient est repérée par `customer_unique_id`, non utilisé ici.

---

## Correspondance des clés

| Contrôle | Résultat |
| --- | --- |
| Articles dont la commande n'existe pas dans orders | 0 |
| Commandes sans aucun article (tous statuts) | 775 |
| Commandes **livrées** sans aucun article | 0 |
| Commandes dont le client n'existe pas dans customers | 0 |
| Nombre maximal de commandes par `customer_id` | 1 |

Conséquences pour l'étape 01 : les deux jointures sont de cardinalité « un à un »
(`validate="one_to_one"`) ; aucune région manquante n'est attendue, mais le contrôle reste
en place.

---

## Message MQTT (`business/livraisons`)

| Champ | Type | Origine | Règle |
| --- | --- | --- | --- |
| `event_id` | texte | calculé | `run_id:order_id` (déterministe) ; obligatoire |
| `run_id` | texte | argument | Identifie le rejeu ; lettres, chiffres, `-`, `_` ; obligatoire |
| `scenario` | texte | argument | `natif` ou `injecte` ; obligatoire |
| `order_id` | texte | orders | Clé de la commande |
| `published_at` | horodatage UTC ISO 8601 | horloge | Heure réelle d'émission |
| `order_purchase_timestamp` | horodatage | orders | Valeur d'origine |
| `order_delivered_customer_date` | horodatage | orders | Valeur d'origine ; ordonne le rejeu |
| `order_estimated_delivery_date` | horodatage ou nul | orders | Peut être absente |
| `customer_state` | texte ou nul | customers | Région client |
| `items_price_sum` | nombre ou nul | agrégat | Somme de `price` |
| `freight_sum` | nombre ou nul | agrégat | Somme de `freight_value` |
| `n_items` | entier ou nul | agrégat | Nombre d'articles |

Horodatages de la source au format `AAAA-MM-JJ HH:MM:SS` ; `published_at` en ISO 8601 UTC.
Motifs de rejet et de non-éligibilité : voir `docs/etapes/04_contrat_et_qualite.md`.

## Couches Bronze et Silver

**Bronze** (`events.jsonl`, une ligne par réception) : `received_at` (UTC ISO 8601), `topic`,
`qos`, `raw` (texte exact reçu). **Rejets** (`rejets.jsonl`) : mêmes champs + `reason`.

**Silver** (Parquet, une ligne par `event_id`) : les 12 champs du message typés, puis
`received_at`, `delivery_days`, `freight_ratio`, `delivered_date`, `estimated_date`,
`is_late`, `late_days`, `region_known`, `quality_status`, `quality_reason` (22 colonnes).
