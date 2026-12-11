# Mesures Power BI

Définitions métier des mesures. Les formules DAX sont ajoutées par le groupe une fois écrites
dans le rapport. Les valeurs Python sont recalculées par `run_checks.py` sur
`fact_commandes.csv` (rejeu `natif_v1`, modèle Isolation Forest, commandes livrées jusqu'au
2018-08-26) et enregistrées dans `results/controles.json` : elles servent à vérifier les
cartes du rapport.

| Mesure | Définition | Dénominateur | Formule DAX | Valeur Python, toutes périodes | Valeur Python, période de test | Valeur Power BI |
| --- | --- | --- | --- | --- | --- | --- |
| Commandes livrées | Nombre distinct de `order_id` | — | | 94 810 | 17 725 | |
| Durée moyenne de livraison | Moyenne de `delivery_days` calculables | Durées calculables | | 12,5982 j | 9,3920 j | |
| Taux de livraison à l'heure | À l'heure / commandes avec les deux dates valides | Dates réelle et estimée valides | | 93,27 % (sur 94 810) | 95,40 % (sur 17 725) | |
| Jours de retard observés | Nombre de commandes en retard et moyenne de `late_days` | Commandes en retard | | 6 379 ; 10,5518 j | 816 ; 8,4179 j | |
| Fret total | Somme de `freight_sum` | — | | 2 159 286,46 | 448 891,51 | |
| Ratio de fret | Somme du fret / somme de la valeur des articles | Somme des valeurs | | 0,166043 | 0,180736 | |
| Taux d'alertes | Signalées / évaluées | Commandes évaluées | | 1,40 % (1 323 / 94 810) | 1,53 % (272 / 17 725) | |
| Effectifs de contrôle | Non évaluées, sans date promise | — | | 0 ; 0 | 0 ; 0 | |

- **Taux d'alertes** : à lire de préférence avec le segment `periode = test`. Sur l'apprentissage
  et la validation, les modèles ont déjà vu des commandes comparables, le taux n'y est pas un
  bilan honnête.
- Unité monétaire de la source, sans conversion ; articles + fret n'est ni une marge ni un
  chiffre d'affaires.

Après le lot de démonstration : cliquer sur **Actualiser** dans Power BI Desktop puis relancer
`run_checks.py` pour obtenir les nouvelles valeurs de référence.
