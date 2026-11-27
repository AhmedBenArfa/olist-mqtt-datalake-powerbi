# Mesures Power BI

Définitions métier des mesures. Les formules DAX sont ajoutées par le groupe une fois écrites
dans le rapport, avec la valeur de référence recalculée en Python sur Gold pour comparaison.

| Mesure | Définition | Dénominateur | Formule DAX | Valeur Python | Valeur Power BI |
| --- | --- | --- | --- | --- | --- |
| Commandes livrées | Nombre distinct de `order_id` | — | | | |
| Durée moyenne de livraison | Moyenne de `delivery_days` calculables | Durées calculables | | | |
| Taux de livraison à l'heure | À l'heure / commandes avec les deux dates valides | Dates réelle et estimée valides | | | |
| Jours de retard observés | Nombre de commandes en retard et moyenne de `late_days` | Commandes en retard | | | |
| Fret total | Somme de `freight_sum` | — | | | |
| Ratio de fret | Somme du fret / somme de la valeur des articles | Somme des valeurs | | | |
| Taux d'alertes | Signalées / évaluées | Commandes évaluées | | | |
| Effectifs de contrôle | Exclues, non évaluées, sans date promise | — | | | |

Après un nouveau lot natif : cliquer sur **Actualiser** dans Power BI Desktop puis comparer
de nouveau les totaux.
