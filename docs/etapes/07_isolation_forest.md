# Étape 7 — Isolation Forest

*Projet « Livraisons et commandes atypiques » · 2026-12-10*

## Objectif

Construire la **deuxième méthode de détection**. La règle statistique regarde chaque
variable séparément, région par région. Isolation Forest regarde le **profil complet** d'une
commande (valeur, fret, ratio de fret, durée) et repère les combinaisons rares.

```
work/orders_split.parquet  (période apprentissage, commandes éligibles)
        |
        v
04_fit_iforest.py  ------>  models/iforest.joblib  (le modèle entraîné)
                   ------>  models/features.json   (variables, transformations, réglages)
                                      |
                                      v
common/detectors.py : iforest_scores()  (utilisée par le script 05 et le subscriber)
```

| Élément | Contenu |
| --- | --- |
| **Entrée** | `work/orders_split.parquet`, lignes de la période `apprentissage` uniquement |
| **Sorties** | `models/iforest.joblib`, `models/features.json` |
| **Ce qui n'est pas fait ici** | Le seuil d'alerte : il sera fixé sur la **validation** (script 05) |

## 1. Le principe

Isolation Forest construit des **arbres de coupes au hasard** : à chaque étape, il choisit une
variable au hasard, puis une valeur de coupe au hasard entre le minimum et le maximum de
cette variable, et sépare les commandes en deux groupes. Il recommence jusqu'à ce que chaque
commande soit seule.

- Une commande **ordinaire**, entourée de nombreuses commandes semblables, demande
  **beaucoup** de coupes pour être isolée.
- Une commande **rare** (fret très lourd pour un petit article, par exemple) est isolée en
  **peu** de coupes.

Le score combine le nombre moyen de coupes sur 200 arbres : moins il faut de coupes, plus le
score est élevé.

## 2. La décision prise : variables et transformations (point ouvert 5)

**Pourquoi la transformation compte.** Les coupes sont tirées au hasard entre le minimum et
le maximum. La valeur des articles va de 2,29 à 13 440 avec une médiane de 85 : presque
toutes les coupes tombent dans la longue queue des commandes très chères, et le modèle ne
repère plus que ces commandes. Le logarithme `log1p(x) = log(1 + x)` resserre les grandes
valeurs tout en gardant l'ordre des commandes, et reste défini pour un fret nul.

Asymétrie mesurée sur l'apprentissage (0 = symétrique) :

| Variable | Brute | Après log1p |
| --- | --- | --- |
| `items_price_sum` | 11,47 | 0,29 |
| `freight_sum` | 8,62 | 1,19 |
| `freight_ratio` | 3,77 | 1,89 |
| `delivery_days` | 4,22 | −0,08 |
| `n_items` | 8,37 | 3,96 |

**Options comparées** sur l'apprentissage (2 % des scores les plus élevés, soit 1 159
commandes, même graine) :

| Option | Variables | Ce qui domine les commandes signalées |
| --- | --- | --- |
| C | 5 variables, sans transformation | Les commandes très chères (valeur médiane 480 contre 85) |
| A | 5 variables, log sur les 4 continues | Les commandes de 3 articles ou plus : 61 % des signalées, contre 2,3 % en général |
| B | 5 variables, log sur les 3 montants | Les commandes de 3 articles ou plus : 55 % |
| **D (retenue)** | **4 variables sans `n_items`**, log sur valeur, fret et ratio ; durée brute | Répartition équilibrée entre fret, ratio, valeur et durée |
| E | Comme D, avec log sur la durée | Les livraisons très longues pèsent moins (7 % au-dessus du 99e percentile de durée) |

**Pourquoi D** : le nombre d'articles est une variable presque constante (90 % des commandes
en ont un seul) ; ses rares grandes valeurs sont isolées très vite et accaparent les alertes,
alors qu'une commande de plusieurs articles n'est pas en soi un problème de service. Sans
elle, les alertes portent sur le fret et les délais, qui sont la question métier. `n_items`
reste dans Silver, Gold et Power BI ; il n'est simplement pas donné au modèle. La durée reste
brute pour que les livraisons très longues gardent leur poids.

## 3. Réglages

| Réglage | Valeur | Raison |
| --- | --- | --- |
| `n_estimators` | 200 arbres | Score plus stable qu'avec les 100 arbres par défaut |
| `max_samples` | 256 commandes par arbre | Valeur de référence de la méthode ; chaque arbre voit un petit échantillon, ce qui isole mieux les cas rares |
| `contamination` | `auto` | N'a **aucun effet** sur le score ; le seuil vient de la validation |
| `random_state` | 42 (`seed` de la configuration) | Résultats reproductibles |

Tous ces réglages sont dans `config.json` (`detection.iforest`) et recopiés dans
`models/features.json`.

## 4. Le sens du score

La documentation de scikit-learn (version 1.9.1) indique que `score_samples` renvoie
« l'opposé du score d'anomalie défini dans l'article d'origine » et que « plus il est bas, plus
l'observation est anormale ». Le projet prend donc :

**`score_iforest = −score_samples(X)`**, qui **augmente** avec le caractère inhabituel, entre 0
et 1. Une commande non éligible garde un score **vide**.

## 5. Le code

| Fichier | Fonction | Rôle |
| --- | --- | --- |
| `common/features.py` | `model_matrix()` | Construit le tableau des variables et applique les transformations décrites dans `features.json` (même code à l'entraînement et dans le subscriber) |
| `common/detectors.py` | `load_iforest()` | Relit le modèle et sa description |
| | `iforest_scores()` | Calcule `score_iforest` pour les commandes éligibles ; vide pour les autres |
| `04_fit_iforest.py` | `build_spec()` | Écrit la description du modèle à partir de la configuration |
| | `train()` | Entraîne la forêt |
| | `extreme_and_median_orders()` | Fabrique deux commandes de contrôle (médiane, extrême) |
| | `run_checks()` | Sept contrôles bloquants |

## 6. Résultats (exécution du 2026-12-10)

57 917 commandes éligibles d'apprentissage.

| Minimum | Médiane | 90e percentile | 98e percentile | 99e percentile | Maximum |
| --- | --- | --- | --- | --- | --- |
| 0,3667 | 0,4257 | 0,5292 | 0,6175 | 0,6453 | 0,7428 |

Profil des 2 % de scores les plus élevés (1 159 commandes), à titre descriptif :

| Variable | Médiane des signalées | Médiane de l'ensemble | Part au-dessus du 99e percentile |
| --- | --- | --- | --- |
| Valeur des articles | 134,70 | 84,99 | 20 % |
| Fret | 56,24 | 16,46 | 35 % |
| Ratio de fret | 0,62 | 0,22 | 33 % |
| Durée (jours) | 19,65 | 11,17 | 15 % |

Contrairement à la règle statistique, Isolation Forest repère aussi des valeurs
**inhabituellement basses** : 16 % des commandes signalées ont une valeur d'articles parmi le
1 % le plus bas.

**Comparaison avec la règle statistique** (2 % les plus élevés de chaque méthode sur
l'apprentissage) : 456 commandes signalées par les deux, 703 par Isolation Forest seul, 703
par la règle seule ; corrélation de rang entre les deux scores : 0,43. Les deux méthodes ne
voient pas les mêmes choses, ce qui justifie de les comparer.

## 7. Contrôles

| Contrôle | Résultat |
| --- | --- |
| Seules des commandes d'apprentissage sont lues | OK |
| Seules des commandes éligibles servent à l'entraînement | OK |
| Aucune valeur infinie ou vide après transformation | OK |
| Chaque commande éligible a un score | OK |
| Deux entraînements successifs donnent exactement les mêmes scores | OK |
| Le modèle relu sur disque donne exactement les mêmes scores | OK |
| Une commande extrême (double du quantile 99,9 % sur chaque variable) a un score plus élevé qu'une commande médiane (0,8081 contre 0,3721) | OK |
| Deux exécutions du script donnent des fichiers identiques (même empreinte SHA-256) | OK |

## Points clés

- **Isoler plutôt que décrire.** Isolation Forest ne calcule pas de moyenne : il mesure
  combien de coupes au hasard il faut pour isoler une commande. Les profils rares sont isolés
  vite et obtiennent un score élevé.
- **Transformation logarithmique.** Les coupes sont tirées entre le minimum et le maximum :
  sans logarithme, les montants extrêmes accaparent les coupes et les alertes.
- **Choix des variables.** `n_items` a été retiré du modèle parce qu'il dominait les alertes
  sans lien avec la qualité de service ; il reste disponible pour l'analyse.
- **Sens du score.** Le score de scikit-learn baisse quand la commande est anormale ; le
  projet utilise son opposé pour que les deux méthodes aient le même sens.
- **Reproductibilité.** Graine fixée : deux entraînements donnent exactement les mêmes scores,
  et le modèle relu par le subscriber donnera les mêmes scores qu'à l'entraînement.
- **Deux méthodes complémentaires.** Moins de la moitié des commandes les plus atypiques
  sont communes aux deux méthodes : la règle regarde chaque variable dans sa région,
  Isolation Forest le profil d'ensemble.
