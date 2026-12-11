# Mesures Power BI

Les mesures du rapport `powerbi/LivraisonsAtypiques.pbip` sont toutes rangées dans la table
**Mesures**, en six dossiers : 1. Volumes, 2. Délais et ponctualité, 3. Frais, 4. Alertes,
5. Méthodes, 6. Fiche commande. On les retrouve dans Power BI Desktop, volet **Données**, et on
lit une formule en cliquant sur la mesure (barre de formule).

Les valeurs Python sont recalculées par `run_checks.py` sur les exports Gold (rejeu `natif_v1`,
modèle Isolation Forest, commandes livrées jusqu'au 2018-08-26) et enregistrées dans
`results/controles.json`. Elles servent à vérifier les cartes du rapport.

## 1. Vérification des cartes

Valeurs Power BI relevées le 2026-12-11 sur les pages du rapport, sans segment (toutes
périodes). Pour la période de test : segment **Période du découpage = test**, puis relever les
cartes dans la dernière colonne.

| Mesure | Python, toutes périodes | Power BI, toutes périodes | Python, période de test | Power BI, période de test |
| --- | --- | --- | --- | --- |
| Commandes livrées | 94 810 | 94 810 | 17 725 | |
| Durée moyenne de livraison | 12,5982 j | 12,6 | 9,3920 j | |
| Durée médiane de livraison | 10,2577 j | 10,3 | 7,7222 j | |
| Taux de livraison à l'heure | 93,27 % (sur 94 810) | 93,3 % | 95,40 % (sur 17 725) | |
| Commandes en retard | 6 379 | 6 379 | 816 | |
| Taux de retard | 6,73 % | — (graphique) | 4,60 % | |
| Retard moyen (jours) | 10,5518 j | 10,6 | 8,4179 j | |
| Fret total | 2 159 286,46 | 2 159 286,46 | 448 891,51 | |
| Valeur des articles | 13 004 353,70 | — (dénominateur) | 2 483 692,34 | |
| Ratio de fret | 16,60 % | 16,6 % | 18,07 % | |
| Fret moyen par commande | 22,77 | 22,77 | 25,33 | |
| Commandes évaluées | 94 810 | 94 810 | 17 725 | |
| Commandes signalées (à examiner) | 1 323 | 1 323 | 272 | |
| Taux d'alertes | 1,40 % | 1,40 % | 1,53 % | |
| Commandes non évaluées | 0 | 0 | 0 | |
| Commandes sans date promise | 0 | 0 | 0 | |
| Signalées par Isolation Forest | 1 323 | 1 323 | 272 | |
| Signalées par la règle statistique | 1 489 | 1 489 | 238 | |
| Signalées par les deux méthodes | 482 | 482 | 84 | |
| Taux d'alertes de la règle statistique | 1,57 % | — (graphique) | 1,34 % | |
| Commandes hors rejeu | 8 | 8 | 8 (non filtrées) | |

Les valeurs de la période de test sont celles de l'évaluation (fiche 12) : 272 commandes
signalées par Isolation Forest (1,53 %), 238 par la règle (1,34 %), 84 en commun.

Après le lot de démonstration : cliquer sur **Actualiser** dans Power BI Desktop, puis relancer
`run_checks.py` pour obtenir les nouvelles valeurs de référence.

## 2. Règles d'écriture communes

| Règle | Pourquoi |
| --- | --- |
| Les commandes se comptent avec `DISTINCTCOUNT ( FactCommandes[order_id] )` ou `COUNTROWS` | `order_id` est un identifiant : il n'est jamais sommé |
| Tous les taux utilisent `DIVIDE ( numérateur, dénominateur )` | Pas d'erreur si le dénominateur est nul ou vide (une région sans commande, un lot pas encore publié) |
| Les comptages se terminent par `+ 0` | Une carte affiche 0 au lieu de « (Vide) » quand aucune commande ne répond au critère |
| Ponctualité et retard comptés sur la colonne texte `statut_livraison` | En DAX, `BLANK () = 0` est vrai : un filtre `is_late = 0` compterait aussi les commandes **sans** date promise comme « à l'heure ». La colonne texte distingue les trois cas sans ambiguïté |
| Ratio de fret d'un groupe = somme du fret / somme de la valeur des articles | La moyenne des ratios par commande donnerait le même poids à une commande de 3 et de 3 000 ; elle n'est jamais utilisée |
| Montants dans l'unité de la source | Aucune conversion ; articles + fret n'est ni une marge ni un chiffre d'affaires |

## 3. Colonnes ajoutées dans Power Query

Les mesures s'appuient sur quelques colonnes calculées à l'import (Accueil > Transformer les
données). Les exports Gold ne sont pas modifiés.

| Table | Colonne | Règle |
| --- | --- | --- |
| FactCommandes | `freight_ratio` | `freight_sum / items_price_sum`, vide si la valeur des articles est nulle ou absente |
| FactCommandes | `statut_livraison` | « Sans date promise » si `is_late` est vide, « En retard » si `is_late = 1`, sinon « À l'heure » |
| FactCommandes | `decision_libelle` | `signalee` → « Commande à examiner », `non_signalee` → « Non signalée », vide → « Non évaluée » |
| FactCommandes | `lot` | « Lot de démonstration » si `delivered_date` ≥ paramètre `DebutLotDemo` (2018-08-27), sinon « Rejeu principal » |
| DimDateLivraison | `periode_ordre` | 1 apprentissage, 2 validation, 3 test : trie les périodes dans l'ordre du temps |
| DimDateLivraison | `debut_mois` | Premier jour du mois de livraison : axe des courbes mensuelles |
| ComparaisonMethodes | `accord`, `accord_ordre` | Les deux méthodes / Isolation Forest seul / Règle statistique seule / Aucune méthode / Non évaluée |

Deux paramètres (Accueil > Transformer les données > Gérer les paramètres) :
`DossierProjet`, le dossier du projet sur le poste, et `DebutLotDemo`, le premier jour du lot
de démonstration.

## 4. Les mesures, dossier par dossier

### 1. Volumes

| Mesure | Formule DAX | Lecture |
| --- | --- | --- |
| Commandes livrées | `DISTINCTCOUNT ( FactCommandes[order_id] )` | Nombre de commandes ; une commande = une ligne du fait |
| Commandes hors rejeu | `COUNTROWS ( HorsRejeu ) + 0` | Livrées sans date de livraison client (`quality/hors_rejeu.csv`) : elles ne sont pas dans le fait, donc les segments ne les filtrent pas |

### 2. Délais et ponctualité

| Mesure | Formule DAX | Lecture |
| --- | --- | --- |
| Durée moyenne de livraison | `AVERAGE ( FactCommandes[delivery_days] )` | Achat → livraison en jours décimaux ; `AVERAGE` ignore les durées vides |
| Durée médiane de livraison | `MEDIAN ( FactCommandes[delivery_days] )` | Moins sensible aux livraisons très longues : l'écart moyenne / médiane montre leur poids |
| Commandes avec date promise | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[statut_livraison] <> "Sans date promise" ) + 0` | **Dénominateur** de la ponctualité : dates réelle et promise valides |
| Commandes à l'heure | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[statut_livraison] = "À l'heure" ) + 0` | Livrée au plus tard le jour promis (le jour même = à l'heure) |
| Taux de livraison à l'heure | `DIVIDE ( [Commandes à l'heure], [Commandes avec date promise] )` | À l'heure / commandes avec les deux dates |
| Commandes en retard | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[statut_livraison] = "En retard" ) + 0` | Jour de livraison postérieur au jour promis |
| Taux de retard | `DIVIDE ( [Commandes en retard], [Commandes avec date promise] )` | Même dénominateur que la ponctualité |
| Retard moyen (jours) | `CALCULATE ( AVERAGE ( FactCommandes[late_days] ), FactCommandes[statut_livraison] = "En retard" )` | Moyenne calculée **sur les seules commandes en retard** (les 0 des commandes à l'heure n'entrent pas) |
| Commandes sans date promise | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[statut_livraison] = "Sans date promise" ) + 0` | Hors du dénominateur de la ponctualité, mais toujours évaluées par le modèle |

### 3. Frais

| Mesure | Formule DAX | Lecture |
| --- | --- | --- |
| Valeur des articles | `SUM ( FactCommandes[items_price_sum] )` | Somme des prix des articles |
| Fret total | `SUM ( FactCommandes[freight_sum] )` | Somme des frais de transport |
| Ratio de fret | `DIVIDE ( [Fret total], [Valeur des articles] )` | Somme du fret / somme de la valeur, jamais la moyenne des ratios |
| Fret moyen par commande | `DIVIDE ( [Fret total], [Commandes livrées] )` | Fret total / commandes |

### 4. Alertes (modèle retenu : Isolation Forest)

| Mesure | Formule DAX | Lecture |
| --- | --- | --- |
| Commandes évaluées | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[evaluated] = 1 ) + 0` | **Dénominateur** du taux d'alertes : commandes éligibles notées |
| Commandes signalées | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[decision] = "signalee" ) + 0` | Commandes à examiner : score supérieur au seuil figé |
| Taux d'alertes | `DIVIDE ( [Commandes signalées], [Commandes évaluées] )` | À lire sur la période de test : sur l'apprentissage et la validation, le modèle a déjà vu des commandes comparables |
| Commandes non évaluées | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[evaluated] = 0 ) + 0` | Score vide et motif : jamais comptées comme normales |
| Commandes non éligibles | `CALCULATE ( COUNTROWS ( FactCommandes ), FactCommandes[quality_status] = "non_eligible" ) + 0` | Même effectif vu par le statut de qualité |

### 5. Méthodes (table ComparaisonMethodes)

| Mesure | Formule DAX | Lecture |
| --- | --- | --- |
| Commandes comparées | `COUNTROWS ( ComparaisonMethodes ) + 0` | Lignes de `comparaison_methodes.csv` |
| Signalées par Isolation Forest | `CALCULATE ( COUNTROWS ( ComparaisonMethodes ), ComparaisonMethodes[flag_iforest] = 1 ) + 0` | Modèle retenu |
| Signalées par la règle statistique | `CALCULATE ( COUNTROWS ( ComparaisonMethodes ), ComparaisonMethodes[flag_stat] = 1 ) + 0` | Méthode de comparaison |
| Signalées par les deux méthodes | `CALCULATE ( COUNTROWS ( ComparaisonMethodes ), ComparaisonMethodes[flag_stat] = 1, ComparaisonMethodes[flag_iforest] = 1 ) + 0` | Deux filtres dans le même `CALCULATE` = les deux conditions à la fois |
| Taux d'alertes de la règle statistique | `DIVIDE ( [Signalées par la règle statistique], CALCULATE ( COUNTROWS ( ComparaisonMethodes ), NOT ISBLANK ( ComparaisonMethodes[flag_stat] ) ) )` | Dénominateur : commandes notées par la règle |
| Taux d'alertes d'Isolation Forest | `DIVIDE ( [Signalées par Isolation Forest], CALCULATE ( COUNTROWS ( ComparaisonMethodes ), NOT ISBLANK ( ComparaisonMethodes[flag_iforest] ) ) )` | Dénominateur : commandes notées par Isolation Forest |
| Seuil figé | `MAX ( FactCommandes[threshold] )` | Seuil de la version `v1`, le même pour toutes les commandes |

La table ComparaisonMethodes est reliée au fait par `order_id` : les segments de période et de
région la filtrent aussi, sans que la règle statistique entre dans les mesures principales.

### 6. Fiche commande (page d'extraction)

La page reçoit **une** commande par Extraire (clic droit sur une ligne de liste). Les mesures
lisent sa valeur avec `SELECTEDVALUE`, qui renvoie vide quand plusieurs commandes sont visibles.

| Mesure | Formule DAX |
| --- | --- |
| Commande affichée | `IF ( HASONEVALUE ( FactCommandes[order_id] ), VALUES ( FactCommandes[order_id] ), "Aucune commande choisie" )` |
| Région de la commande | `SELECTEDVALUE ( FactCommandes[customer_state] )` |
| Décision du modèle | `SELECTEDVALUE ( FactCommandes[decision_libelle] )` |
| Score de la commande | `SELECTEDVALUE ( FactCommandes[score] )` |
| Durée de la commande | `SELECTEDVALUE ( FactCommandes[delivery_days] )` |
| Ratio de fret de la commande | `SELECTEDVALUE ( FactCommandes[freight_ratio] )` |
| Valeur de la commande | `SELECTEDVALUE ( FactCommandes[items_price_sum] )` |
| Fret de la commande | `SELECTEDVALUE ( FactCommandes[freight_sum] )` |
| Articles de la commande | `SELECTEDVALUE ( FactCommandes[n_items] )` |
| Statut de livraison | `SELECTEDVALUE ( FactCommandes[statut_livraison] )` |
| Jours de retard de la commande | `SELECTEDVALUE ( FactCommandes[late_days] )` |
| Score de la règle statistique | `SELECTEDVALUE ( ComparaisonMethodes[score_stat] )` |
| Décision de la règle statistique | `IF ( HASONEVALUE ( FactCommandes[order_id] ), SWITCH ( SELECTEDVALUE ( ComparaisonMethodes[flag_stat] ), 1, "Signalée", 0, "Non signalée", "Non évaluée" ) )` |

Les quatre références de la région suivent le même modèle : retenir la région de la commande,
retirer le filtre sur la commande, garder les autres segments (période, dates).

```dax
Durée médiane de la région =
VAR Region = SELECTEDVALUE ( FactCommandes[customer_state] )
RETURN
    CALCULATE (
        MEDIAN ( FactCommandes[delivery_days] ),
        REMOVEFILTERS ( FactCommandes ),
        FactCommandes[customer_state] = Region
    )
```

| Mesure | Expression placée dans `CALCULATE` |
| --- | --- |
| Durée médiane de la région | `MEDIAN ( FactCommandes[delivery_days] )` |
| Ratio de fret de la région | `DIVIDE ( SUM ( FactCommandes[freight_sum] ), SUM ( FactCommandes[items_price_sum] ) )` |
| Commandes de la région | `DISTINCTCOUNT ( FactCommandes[order_id] )` |
| Taux d'alertes de la région | `[Taux d'alertes]` |

Ces valeurs sont des **repères descriptifs**, pas des seuils : la décision vient uniquement du
score et du seuil figé.

## Points clés

- **Chaque taux a un dénominateur explicite** : commandes avec date promise pour la
  ponctualité et le retard, commandes évaluées pour les alertes, somme des valeurs pour le
  ratio de fret.
- **La ponctualité se compte sur une colonne texte**, parce qu'en DAX une valeur vide est égale
  à 0 : les commandes sans date promise ne sont jamais comptées « à l'heure ».
- **Les cartes du rapport sont vérifiées** contre les valeurs recalculées en Python sur Gold
  (`run_checks.py`) ; toutes les valeurs relevées sans segment sont identiques.
- **Le taux d'alertes se lit sur la période de test** : 1,53 % pour Isolation Forest, sous le
  budget de 2 % fixé sur la validation.
