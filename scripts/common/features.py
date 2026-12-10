"""Variables calculées à partir d'une commande : durée, ratio de fret, retard.

Ces fonctions sont les SEULES à calculer ces variables. Elles servent hors
ligne (découpage, entraînement, calibration) et en ligne (subscriber), pour que
la même commande donne toujours les mêmes valeurs. Elles travaillent sur des
colonnes pandas entières (une Series = une colonne).
"""

import numpy as np
import pandas as pd

SECONDS_PER_DAY = 86_400


def calendar_day(timestamps):
    """Ramène des horodatages à leur jour calendaire (heure mise à minuit).

    Entrée : Series d'horodatages (valeurs vides admises).
    Sortie : Series d'horodatages à 00:00:00 ; vide reste vide.
    Règle : sert au découpage des périodes et au calcul du retard, qui se
    comparent sur des jours, pas sur des heures.
    """
    return timestamps.dt.normalize()


def delivery_days(purchase, delivered):
    """Durée entre l'achat et la livraison client, en jours décimaux.

    Entrée : Series des dates d'achat et des dates de livraison.
    Sortie : Series de réels (ex. 9,29 jours) ; vide si une des deux dates manque.
    Règle : aucun arrondi ici ; on arrondit seulement à l'affichage, après agrégation.
    Une durée négative n'est pas corrigée : elle sera marquée non éligible.
    """
    return (delivered - purchase).dt.total_seconds() / SECONDS_PER_DAY


def freight_ratio(freight_sum, items_price_sum):
    """Ratio du fret sur la valeur des articles d'une commande.

    Entrée : Series du fret total et de la valeur totale des articles.
    Sortie : Series de réels ; vide si la valeur des articles est vide, nulle
    ou négative (division impossible ou sans sens).
    Règle : pour un groupe de commandes, le ratio se calcule ailleurs comme
    somme du fret / somme des valeurs, jamais comme moyenne de ces ratios.
    """
    valid_denominator = items_price_sum > 0
    return (freight_sum / items_price_sum).where(valid_denominator)


def is_late(delivered_day, estimated_day):
    """Indique si la livraison a eu lieu après le jour promis.

    Entrée : Series des jours calendaires de livraison et de date promise.
    Sortie : Series d'entiers 1 (en retard), 0 (à l'heure) ou vide (date manquante).
    Règle : livré le jour promis = à l'heure ; comparaison sur les jours,
    car la date promise est enregistrée à minuit.
    """
    late = (delivered_day > estimated_day).astype("Int64")
    return late.mask(delivered_day.isna() | estimated_day.isna())


def late_days(delivered_day, estimated_day):
    """Nombre de jours de retard par rapport au jour promis.

    Entrée : Series des jours calendaires de livraison et de date promise.
    Sortie : Series d'entiers ≥ 0 (0 si à l'heure ou en avance) ; vide si une date manque.
    """
    gap = (delivered_day - estimated_day).dt.days.astype("Int64")
    return gap.clip(lower=0)


def add_delivery_features(orders):
    """Ajoute toutes les variables calculées à une table de commandes.

    Entrée : DataFrame avec order_purchase_timestamp, order_delivered_customer_date,
    order_estimated_delivery_date, items_price_sum, freight_sum.
    Sortie : copie du DataFrame avec delivery_days, freight_ratio, delivered_date,
    estimated_date, is_late, late_days.
    """
    result = orders.copy()
    result["delivery_days"] = delivery_days(
        result["order_purchase_timestamp"], result["order_delivered_customer_date"]
    )
    result["freight_ratio"] = freight_ratio(result["freight_sum"], result["items_price_sum"])
    result["delivered_date"] = calendar_day(result["order_delivered_customer_date"])
    result["estimated_date"] = calendar_day(result["order_estimated_delivery_date"])
    result["is_late"] = is_late(result["delivered_date"], result["estimated_date"])
    result["late_days"] = late_days(result["delivered_date"], result["estimated_date"])
    return result


# Transformations autorisées pour les variables du modèle (nom écrit dans models/features.json)
TRANSFORMS = {
    "aucune": lambda values: values,
    "log1p": np.log1p,
}


def model_matrix(orders, spec):
    """Construit le tableau de variables donné à Isolation Forest.

    Entrée : DataFrame de commandes avec les variables calculées ; description
    du modèle lue dans models/features.json (`variables`, `transformations`).
    Sortie : DataFrame de réels, une colonne par variable, dans l'ordre de `variables`.
    Règle : les mêmes transformations sont appliquées à l'entraînement et dans
    le subscriber. log1p(x) = log(1 + x) resserre les très grandes valeurs
    (montants de 2 à plus de 13 000) tout en gardant l'ordre des commandes, et
    reste défini pour un fret nul.
    """
    matrix = pd.DataFrame(index=orders.index)
    for variable in spec["variables"]:
        transform = TRANSFORMS[spec["transformations"][variable]]
        matrix[variable] = transform(orders[variable].astype("float64"))
    return matrix
