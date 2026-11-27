# Étape 3 — Variables communes et découpage chronologique

*Projet « Livraisons et commandes atypiques » · 2026-11-27*

## Objectif

1. Écrire **une seule fois** les calculs de durée, de ratio de fret et de retard
   (`scripts/common/features.py`), pour que l'entraînement hors ligne et le subscriber en
   ligne donnent exactement les mêmes valeurs.
2. Découper les 96 470 commandes en trois périodes **chronologiques** : apprentissage,
   validation, test (`scripts/02_split_periods.py`).

## 1. Pourquoi découper, et ce que veut dire « entraîner » ici

La base ne contient **aucune étiquette** « anomalie oui / non ». Les détecteurs n'apprennent
donc pas à prédire une étiquette : ils apprennent **à quoi ressemble une commande
habituelle**, puis donnent un score élevé aux commandes qui s'en écartent.

| Période | Part | Analogie | Usage |
| --- | --- | --- | --- |
| Apprentissage | ~60 % | Les cours qu'on étudie | Références statistiques par région ; entraînement d'Isolation Forest |
| Validation | ~20 % | L'examen blanc | Réglage du seuil de chaque méthode (~2 % de commandes signalées) |
| Test | ~20 % | L'examen final, jamais vu avant | Bilan honnête, **sans rien ajuster** |

**Chronologique, jamais aléatoire** : en entreprise, on construit le modèle avec le passé et
on l'applique aux commandes suivantes. Un tirage au hasard mettrait des commandes de 2018
dans l'apprentissage et des commandes de 2017 dans le test : le modèle « verrait le futur »
(fuite temporelle).

**Coupure sur un jour entier** : toutes les commandes livrées le même jour sont dans la même
période, pour que la frontière soit nette.

## 2. `scripts/common/features.py` — les variables

| Fonction | Calcul | Résultat si une donnée manque |
| --- | --- | --- |
| `calendar_day(t)` | Horodatage ramené à minuit (`dt.normalize()`) | Vide |
| `delivery_days(achat, livraison)` | (livraison − achat) en secondes / 86 400 → jours décimaux, **sans arrondi** | Vide |
| `freight_ratio(fret, valeur)` | fret / valeur des articles, seulement si valeur > 0 | Vide (division impossible ou sans sens) |
| `is_late(jour_livré, jour_promis)` | 1 si jour livré > jour promis, sinon 0 | Vide |
| `late_days(jour_livré, jour_promis)` | Écart en jours, ramené à 0 si à l'heure ou en avance | Vide |
| `add_delivery_features(table)` | Ajoute les six colonnes ci-dessus à une table | — |

Ces fonctions travaillent sur des **colonnes entières** (Series pandas) : elles s'appliquent
aussi bien aux 96 470 commandes d'un coup qu'à un lot de 100 messages dans le subscriber.

### Vérification sur des cas limites

| Cas testé | Durée (jours) | Ratio | `is_late` | `late_days` |
| --- | --- | --- | --- | --- |
| Livré le jour promis à 23 h 59 | 9,58 | 0,20 | **0** | 0 |
| Livré le lendemain à 00 h 01 | 9,58 | 0,20 | **1** | 1 |
| Livré 5 jours en avance | 4,08 | 0,20 | 0 | 0 |
| Date promise absente | 9,08 | 0,20 | vide | vide |
| Valeur des articles = 0 | 9,08 | **vide** | 0 | 0 |
| Livraison avant l'achat | **−1,00** | 0,20 | 0 | 0 |

Deux livraisons à **deux minutes d'écart** donnent un verdict différent : c'est l'effet
voulu de la règle « livré le jour promis = à l'heure ». Une durée négative n'est **pas
corrigée** : la commande sera marquée non éligible (motif `livraison_avant_achat`).

## 3. `scripts/02_split_periods.py` — le découpage

```powershell
.\env\Scripts\python.exe scripts\02_split_periods.py --config config\config.json
```

| Fonction | Ce qu'elle fait |
| --- | --- |
| `main()` | Vérifie que les parts de la configuration font 1 ; lit `work/orders_prepared.parquet` ; trie par date de livraison puis `order_id` ; compte les commandes par jour |
| `choose_cut_days()` | Calcule la part **cumulée** des commandes jour après jour, et choisit le jour dont la part cumulée est la plus proche de 60 %, puis de 80 % (60 + 20). En cas d'égalité, le jour le plus ancien gagne : le résultat est toujours le même |
| `assign_period()` | Jour ≤ 1re coupure → apprentissage ; jour ≤ 2e coupure → validation ; sinon test |
| `build_manifest()` | Pour chaque période : effectif, part réelle et visée, premier et dernier jour, première et dernière livraison, nombre de jours |
| `run_checks()` | Six contrôles (ci-dessous) ; un échec → code de sortie 1 |

### Résultat

| Période | Commandes | Part réelle | Premier jour | Dernier jour | Jours |
| --- | --- | --- | --- | --- | --- |
| Apprentissage | 57 917 | 60,04 % | 2016-10-11 | 2018-03-20 | 461 |
| Validation | 19 168 | 19,87 % | 2018-03-21 | 2018-06-07 | 79 |
| Test | 19 385 | 20,09 % | 2018-06-08 | 2018-10-17 | 105 |
| **Total** | **96 470** | 100 % | | | |

Coupures : fin de l'apprentissage le **2018-03-20**, fin de la validation le **2018-06-07**.
Les parts ne tombent pas exactement sur 60/20/20 parce qu'on ne coupe jamais un jour en deux.

| Contrôle | Résultat |
| --- | --- |
| Aucun jour présent dans deux périodes | OK |
| Bornes strictement croissantes | OK |
| Somme des trois effectifs = total | OK |
| Aucune période vide | OK |
| `order_id` unique | OK |
| Aucune date de livraison absente | OK |
| Relancer le script redonne le même fichier | OK (empreinte identique) |

Sorties : `work/orders_split.parquet` (la table commande + la colonne `periode`) et
`models/manifest_periodes.json` (le manifeste, versionné).

**Remarque à garder pour le rapport.** L'apprentissage couvre 17 mois, la validation et le test
environ 2,5 et 3,5 mois. Le test correspond à l'été et à l'automne 2018 : une saisonnalité
différente peut à elle seule faire varier le taux d'alertes.

## 4. Périmètre du rejeu natif (point ouvert n°1)

Recommandation : **rejouer toutes les commandes** (option A de la feuille de route). Power BI
couvre alors 2016–2018 (« évolution par période »), tandis que l'évaluation des détecteurs
est calculée **uniquement sur le test** grâce à la colonne `periode`. La colonne `periode`
n'est pas envoyée dans le message MQTT : elle sera retrouvée à partir des dates de coupure
du manifeste. Décision à confirmer par Ahmed et l'enseignant.

## Points clés

- **Entraîner sans étiquette.** Faute d'étiquette d'anomalie, les détecteurs apprennent le
  profil habituel des commandes ; une commande qui s'en écarte reçoit un score élevé.
- **Trois périodes.** L'apprentissage sert à construire les références et le modèle, la
  validation à régler les seuils, le test à mesurer le résultat sans aucune retouche.
- **Chronologie et jours entiers.** Le découpage suit l'ordre des livraisons pour qu'aucune
  commande récente n'influence l'évaluation de commandes plus anciennes (fuite temporelle).
  Les commandes d'un même jour restent ensemble pour que la frontière soit nette.
- **Choix des coupures.** `choose_cut_days()` calcule, jour après jour, la part cumulée des
  commandes livrées et retient le jour le plus proche de 60 %, puis de 80 %.
- **Retard au jour près.** Une livraison à 23 h 59 le jour promis est à l'heure ; à 00 h 01
  le lendemain, elle compte un jour de retard.
- **Une seule source de calcul.** `features.py` sert à la fois hors ligne et dans le
  subscriber : une même commande obtient toujours les mêmes valeurs, à l'entraînement comme
  dans le flux.
