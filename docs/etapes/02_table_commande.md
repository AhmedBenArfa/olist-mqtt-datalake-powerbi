# Étape 2 — Construction de la table commande

*Projet « Livraisons et commandes atypiques » · 2026-11-27*

## Objectif

Transformer les trois CSV en **une seule table : une ligne = une commande livrée**, avec la
valeur totale de ses articles, son fret total, son nombre d'articles et la région du client.
C'est cette table que le publisher rejouera dans MQTT : **un message = une commande complète**.

| Élément | Détail |
| --- | --- |
| Entrée | Les 3 CSV de `source/` |
| Script | `scripts/01_prepare_orders.py` |
| Sorties | `work/orders_prepared.parquet` (table commande) ; `quality/hors_rejeu.csv` (commandes livrées sans date) ; `quality/controles_jointures.json` (contrôles et effectifs) |
| Contrôles bloquants | Une ligne par `order_id` à chaque étape ; totaux prix et fret identiques avant et après ; cardinalités imposées aux jointures |
| Règles du projet concernées | Agrégation avant jointure · périmètre `delivered` avec date · aucune valeur inventée · aucune ligne supprimée sans motif |

```powershell
.\env\Scripts\python.exe scripts\01_prepare_orders.py --config config\config.json
```

## 1. Le schéma du traitement

```
order_items (112 650 lignes, 1 ligne = 1 article)
      |
      |  1. AGRÉGATION par order_id
      v
agrégat articles (98 666 lignes, 1 ligne = 1 commande)
      |
orders (99 441) --2. JOINTURE GAUCHE par order_id (un à un)--> 99 441 lignes
      |
customers (99 441) --3. JOINTURE GAUCHE par customer_id (plusieurs à un)--> 99 441 lignes
      |
      |  4. FILTRE statut = delivered                         -> 96 478 lignes
      |  5. SÉPARATION selon la date de livraison client
      v                                         v
table commande : 96 470 lignes          hors_rejeu.csv : 8 lignes
(work/orders_prepared.parquet)          (motif date_livraison_absente)
```

## 2. Le script, fonction par fonction

### Lecture avec des types explicites

| Fonction | Ce qu'elle fait | Pourquoi |
| --- | --- | --- |
| `read_orders()` | Lit 6 colonnes de orders ; identifiants en texte ; les 3 dates converties avec le format exact `%Y-%m-%d %H:%M:%S` et `errors="raise"` | Une date illisible arrête le script au lieu de devenir une date vide ou fausse |
| `read_items()` | Lit `order_id` (texte), `order_item_id` (entier), `price` et `freight_value` (réels) | On ne lit que ce qui sert ; les types sont imposés, pas devinés |
| `read_customers()` | Lit `customer_id` et `customer_state` en texte | La région reste un sigle, jamais un nombre |

Les colonnes inutiles (`seller_id`, `product_id`, code postal…) ne sont **pas lues** : moins
de mémoire, et aucune tentation de les utiliser à tort (une commande peut avoir plusieurs
vendeurs).

### `aggregate_items()` — le cœur de l'étape

```python
items.groupby("order_id", as_index=False).agg(
    items_price_sum=("price", "sum"),
    freight_sum=("freight_value", "sum"),
    n_items=("order_item_id", "size"),
)
```

`groupby("order_id")` regroupe toutes les lignes d'une même commande ; `agg` calcule pour
chaque groupe la **somme des prix**, la **somme du fret** et le **nombre de lignes**
(`size` = nombre d'articles, puisque chaque unité est une ligne).

`n_items` est converti en type `Int64` (avec un I majuscule) : c'est un entier qui **accepte
une valeur vide**. Une commande sans aucun article gardera donc un `n_items` vide, et non un
0 inventé ; elle sera marquée non éligible plus tard, dans Silver.

### `build_order_table()` — les deux jointures contrôlées

```python
with_items = orders.merge(aggregated, on="order_id", how="left", validate="one_to_one")
full = with_items.merge(customers, on="customer_id", how="left", validate="many_to_one")
```

- `how="left"` (**jointure gauche**) : on part des commandes et on n'en perd **aucune**, même
  si elles n'ont pas d'article ou pas de client correspondant.
- `validate="one_to_one"` : pandas **refuse** la jointure si une commande avait plusieurs
  lignes dans l'agrégat. C'est la protection contre la multiplication des commandes.
- `validate="many_to_one"` : plusieurs commandes pourraient partager un client, mais un
  `customer_id` ne doit avoir **qu'une seule** ligne dans customers ; sinon, refus.

Avant et après chaque jointure, `check_one_row_per_order()` vérifie que **nombre de lignes =
nombre de `order_id` distincts**, et `check_sum()` compare les totaux de prix et de fret.

### `split_scope()` — le périmètre

1. Garder `order_status == "delivered"`.
2. Les commandes **avec** date de livraison client forment la table commande.
3. Les commandes **sans** date reçoivent le motif `date_livraison_absente` et partent dans
   `quality/hors_rejeu.csv`. Elles ne sont ni supprimées en silence ni complétées par une
   date inventée.
4. Compter les effectifs et refaire les contrôles sur le périmètre final.

### `write_outputs()` et `main()`

- La table commande est écrite en **Parquet** : ce format garde les types (dates, entiers,
  réels), contrairement au CSV.
- Les fichiers sont **remplacés** à chaque exécution : relancer le script redonne
  exactement le même résultat (**idempotence**).
- `main()` enchaîne lecture → agrégation et jointures → périmètre → écriture. Si un seul
  contrôle échoue, le script renvoie le code de sortie 1 et liste les contrôles en échec.

## 3. Résultats de l'exécution

### Les 13 contrôles : tous réussis

| Contrôle | Attendu | Observé | Résultat |
| --- | --- | --- | --- |
| Une ligne par commande — orders source | 99 441 lignes | 99 441 `order_id` distincts | OK |
| Une ligne par commande — agrégat des articles | 98 666 lignes | 98 666 distincts | OK |
| Total des prix : articles → agrégat | 13 591 643,70 | 13 591 643,70 | OK |
| Total du fret : articles → agrégat | 2 251 909,54 | 2 251 909,54 | OK |
| Une ligne par commande — après jointure des articles | 99 441 lignes | 99 441 distincts | OK |
| Une ligne par commande — après jointure des clients | 99 441 lignes | 99 441 distincts | OK |
| Total des prix : articles → table toutes commandes | 13 591 643,70 | 13 591 643,70 | OK |
| Total du fret : articles → table toutes commandes | 2 251 909,54 | 2 251 909,54 | OK |
| Une ligne par commande — table finale | 96 470 lignes | 96 470 distincts | OK |
| Total des prix sur le périmètre | 13 220 248,93 | 13 220 248,93 | OK |
| Total du fret sur le périmètre | 2 198 145,90 | 2 198 145,90 | OK |
| Lignes d'articles du périmètre = somme de `n_items` | 110 189 | 110 189 | OK |
| Livrées avec date + sans date = livrées | 96 478 | 96 478 | OK |

Les montants sont dans l'unité de la source, sans conversion. Les écarts de calcul observés
sont nuls ou de l'ordre de 10⁻¹⁰ (arrondi interne de l'ordinateur) ; la tolérance admise est
de 10⁻⁶, bien en dessous d'un centime.

### Effectifs

| Effectif | Valeur |
| --- | --- |
| Commandes totales | 99 441 |
| Commandes livrées | 96 478 |
| Livrées avec date de livraison → **table commande** | **96 470** |
| Livrées sans date de livraison → `hors_rejeu.csv` | 8 |
| Commandes de la table sans article | 0 |
| Commandes de la table sans région | 0 |
| Commandes de la table sans date promise | 0 |
| Lignes d'articles correspondant à la table | 110 189 |

### L'exemple suivi depuis l'étape 1

| Colonne | Valeur |
| --- | --- |
| `order_id` | `005d9a5423d47281ac463a968b3936fb` |
| `order_purchase_timestamp` | 2017-10-18 12:14:29 |
| `order_delivered_customer_date` | 2017-10-27 19:19:43 |
| `order_estimated_delivery_date` | 2017-11-17 00:00:00 |
| `customer_state` | SP |
| `items_price_sum` | 99,97 |
| `freight_sum` | 45,28 |
| `n_items` | 3 |

Les trois lignes d'articles sont devenues **une** ligne.

### Les 8 commandes hors rejeu

Toutes ont le statut `delivered` mais aucune date de livraison client. Elles ont une date
d'achat, une date promise et des articles (1 chacune), 7 en SP et 1 en RS. Elles restent
tracées avec le motif `date_livraison_absente`.

## 4. Vérifications supplémentaires

| Vérification | Résultat |
| --- | --- |
| Relancer le script donne-t-il le même fichier ? | Oui : empreinte SHA-256 identique entre deux exécutions |
| Le garde-fou bloque-t-il une jointure directe des articles ? | Oui : pandas refuse avec « Merge keys are not unique in right dataset; not a one-to-one merge » |
| Que donnerait cette jointure directe sans garde-fou ? | **113 425 lignes pour 99 441 commandes** : 13 984 lignes en trop, donc des commandes et des montants comptés plusieurs fois |
| Types de la table produite | Identifiants et région en texte ; dates en horodatages ; montants en réels ; `n_items` en entier acceptant le vide |

## 5. Ce qui n'est pas fait ici (et pourquoi)

| Pas encore | Où | Raison |
| --- | --- | --- |
| Durée de livraison, ratio de fret, retard | `common/features.py` | Les **mêmes fonctions** doivent servir hors ligne et dans le subscriber |
| Statut de qualité (éligible ou non) | Silver, via `common/quality.py` | La qualité s'évalue sur le message reçu, pas sur le fichier source |
| Découpage apprentissage / validation / test | Script `02_split_periods.py` | Étape suivante |

## Points clés

- **Enchaînement.** Agrégation des articles → jointure avec les commandes → jointure avec
  les clients → filtre `delivered` → séparation selon la présence d'une date de livraison.
- **`groupby(...).agg(...)`.** Regroupe les lignes d'une même commande et calcule pour chaque
  groupe la somme des prix, la somme du fret et le nombre de lignes. C'est cette étape qui
  ramène la table au grain commande avant toute jointure.
- **`how="left"` et `validate=`.** La jointure gauche conserve toutes les commandes, même
  sans article ou sans client. `validate` fait échouer la jointure si une clé censée être
  unique ne l'est pas : une multiplication de lignes est bloquée au lieu de passer inaperçue.
- **`n_items` vide plutôt que 0.** Une commande sans aucune ligne d'article garde un nombre
  d'articles vide ; inscrire 0 reviendrait à inventer une valeur. Elle sera marquée non
  éligible avec le motif `sans_article`.
- **Résultat chiffré.** 96 470 commandes dans la table, 8 hors rejeu, 110 189 lignes
  d'articles correspondantes. Une jointure directe, sans agrégation, aurait produit 113 425
  lignes pour 99 441 commandes.
- **Parquet pour la table intermédiaire.** Parquet conserve les types (dates, entiers, réels,
  valeurs vides), alors qu'un CSV les réduit à du texte qu'il faudrait reconvertir.
