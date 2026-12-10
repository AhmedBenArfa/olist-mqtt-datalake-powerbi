# Conventions de calcul

Toutes les variables sont calculées par `scripts/common/features.py`, utilisé à la fois hors
ligne (entraînement) et en ligne (subscriber), pour garantir les mêmes résultats.

## Variables par commande

| Variable | Définition |
| --- | --- |
| `delivery_days` | (livraison client − achat) en jours décimaux, **sans arrondi** avant agrégation |
| `freight_ratio` | `freight_sum / items_price_sum` |
| `delivered_date` | Jour calendaire de la livraison client |
| `estimated_date` | Jour calendaire de la date promise |
| `is_late` | 1 si `delivered_date > estimated_date`, 0 sinon, vide si une des deux dates manque. Livraison le jour promis = à l'heure |
| `late_days` | Différence positive des deux dates calendaires, en jours ; 0 si à l'heure ; vide si non calculable |

Cas limites vérifiés (2026-11-27) : livré le jour promis à 23 h 59 → `is_late = 0` ; livré le
lendemain à 00 h 01 → `is_late = 1`, `late_days = 1` ; date promise absente → `is_late` et
`late_days` vides ; valeur des articles nulle → `freight_ratio` vide ; livraison avant achat →
durée négative conservée (commande non éligible).

## Découpage des périodes

Tri par `order_delivered_customer_date` puis `order_id`. Les coupures tombent sur le jour
calendaire de livraison dont la part cumulée est la plus proche de 60 % puis de 80 % (en cas
d'égalité, le jour le plus ancien). Toutes les commandes d'un même jour sont dans la même
période. Résultat dans `models/manifest_periodes.json`.

## Règles d'agrégation

- Le ratio de fret d'un groupe = **somme du fret / somme de la valeur des articles**, jamais
  la moyenne des ratios par commande.
- Articles + fret n'est ni une marge ni le chiffre d'affaires d'Olist.
- Unité monétaire de la source, sans conversion.
- Horodatages de la source conservés tels quels, sans conversion de fuseau.
- Horodatages techniques (`published_at`, `received_at`, `decided_at`) en UTC ISO 8601.

## Sens des scores

Les deux scores **augmentent** avec le caractère inhabituel. Décision : `score > seuil`. Une
commande non éligible a un score **vide**, jamais 0.

### Règle statistique (`score_stat`)

- Références apprises sur les commandes éligibles d'apprentissage : médiane et écart absolu
  médian (médiane des |valeur − médiane|) de `delivery_days` et de `freight_ratio`, par
  `customer_state`.
- Référence globale si la région a moins de `detection.min_region_count` (30) commandes, si
  sa dispersion est nulle, si la région est absente ou inconnue à l'apprentissage.
- Écart = (valeur − médiane) / (1,4826 × écart absolu médian).
- `score_stat` = max(écart durée, écart ratio, 0).
- Calcul unique : `common/detectors.py`, fonction `stat_deviations()`.

### Isolation Forest (`score_iforest`)

- Variables (`models/features.json`) : `items_price_sum`, `freight_sum`, `freight_ratio`
  transformées par log1p(x) = log(1 + x) ; `delivery_days` brute. `n_items` n'est pas utilisé
  par le modèle.
- Transformations appliquées par `model_matrix()` dans `common/features.py`, à l'entraînement
  comme dans le subscriber.
- Entraînement sur les commandes éligibles d'apprentissage : 200 arbres, 256 commandes par
  arbre, `random_state` = `seed`.
- Sens du score : la documentation de scikit-learn 1.9.1 indique que `score_samples` renvoie
  l'opposé du score d'anomalie de l'article d'origine, « plus il est bas, plus c'est
  anormal ». Le projet utilise **`score_iforest = −score_samples(X)`**, qui augmente avec le
  caractère inhabituel (entre 0 et 1).
- Calcul unique : `common/detectors.py`, fonction `iforest_scores()`.

### Seuils (`models/thresholds.json`)

- Seuil de chaque méthode = quantile (1 − `detection.alert_budget`) des scores des commandes
  éligibles de **validation** (interpolation linéaire). Décision : signalée si
  `score > seuil` (inégalité stricte).
- Version `v1` : règle statistique 7,046007 ; Isolation Forest 0,639942 (2,00 % des commandes
  de validation signalées par chaque méthode).
- Seuils figés : empreintes SHA-256 des trois fichiers de modèles enregistrées ; toute
  recalibration exige une nouvelle `detection.model_version`.
