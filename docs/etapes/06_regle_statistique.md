# Étape 6 — Règle statistique par région

*Projet « Livraisons et commandes atypiques » · 2026-12-10*

## Objectif

Construire la **première méthode de détection** : pour chaque région client, apprendre ce
qu'est une durée de livraison et un ratio de fret **habituels**, puis donner à chaque
commande un score qui augmente quand elle s'en écarte.

```
work/orders_split.parquet  (période apprentissage, commandes éligibles)
        |
        v
03_fit_stat_rule.py  ------>  models/stat_rule.json
                                      |
                                      v
common/detectors.py : stat_deviations()  (utilisée par le script 05 et le subscriber)
```

| Élément | Contenu |
| --- | --- |
| **Entrée** | `work/orders_split.parquet`, lignes de la période `apprentissage` uniquement |
| **Sortie** | `models/stat_rule.json` |
| **Ce qui n'est pas fait ici** | Le seuil d'alerte : il sera fixé sur la **validation** (script 05) |

## 1. Pourquoi par région

Le Brésil est très étendu : une livraison vers São Paulo prend en médiane **8,0 jours**, vers
l'Amazonas **25,9 jours**. Avec une seule référence nationale, toutes les commandes du nord
paraîtraient atypiques simplement à cause de leur destination. En comparant chaque commande
**aux commandes de sa propre région**, le score mesure ce qui est inhabituel **pour cette
région**.

## 2. Les deux décisions prises

| Point ouvert | Décision | Raison |
| --- | --- | --- |
| 3 — Dispersion et combinaison | Médiane et écart absolu médian ; score = maximum des deux écarts, borné à 0 | Quelques livraisons très longues ne faussent pas la référence, contrairement à la moyenne et à l'écart-type |
| 4 — Effectif minimal par région | **30** commandes d'apprentissage | Avec un seuil plus élevé, les petites régions du nord seraient comparées à une référence dominée par São Paulo et signalées en série |

Effet du seuil (commandes éligibles d'apprentissage) :

| Seuil | Régions en repli global | Commandes concernées |
| --- | --- | --- |
| **30 (retenu)** | **RR** | **21** |
| 50 | RR, AP | 62 |
| 100 | RR, AP, AC, AM | 212 |
| 200 | 6 régions | 539 |

## 3. Le calcul

Pour chaque variable (`delivery_days`, `freight_ratio`) :

- **Médiane** : la valeur du milieu ; la moitié des commandes est au-dessus, l'autre au-dessous.
- **Écart absolu médian** : la médiane des distances |valeur − médiane|. C'est la largeur
  « habituelle » autour de la médiane.
- **Écart d'une commande** = (valeur − médiane) / (1,4826 × écart absolu médian).
  Le facteur 1,4826 rend cette largeur comparable à un écart-type : un écart de 3 se lit
  comme « environ trois écarts-types au-dessus de l'habitude ».

**Score statistique** = le plus grand des deux écarts, et 0 s'il est négatif.

- Une seule variable inhabituelle suffit à faire monter le score.
- Une livraison **plus rapide** ou un fret **plus léger** que d'habitude donne 0 : la
  question métier porte sur les retards et les frais élevés.
- Commande **non éligible** : score **vide**, jamais 0.

**Exemple** (valeurs de référence arrondies) — une commande livrée à São Paulo en 20 jours, avec
un ratio de fret de 0,50 :

| Variable | Calcul | Écart |
| --- | --- | --- |
| Durée | (20 − 8,03) / (1,4826 × 3,05) | 2,65 |
| Ratio de fret | (0,50 − 0,187) / (1,4826 × 0,086) | 2,46 |
| **Score** | maximum des deux | **2,65** |

La même durée de 20 jours vers l'Amazonas (médiane 25,9 jours) donne un écart négatif : pour
cette région, ce n'est pas une livraison longue.

### Quelle référence pour quelle commande

| Situation | Référence utilisée |
| --- | --- |
| Région avec au moins 30 commandes d'apprentissage | Celle de la région |
| Région en repli (RR) | Globale |
| Région absente du message (`region_known = 0`) | Globale |
| Région jamais vue à l'apprentissage | Globale |

Une région serait aussi mise en repli si son écart absolu médian valait 0 (division
impossible) ; ce cas ne se produit pas sur les données actuelles.

## 4. Le code

| Fichier | Fonction | Rôle |
| --- | --- | --- |
| `common/detectors.py` | `median_and_mad()` | Médiane et écart absolu médian d'une variable |
| | `load_stat_rule()` | Lit `stat_rule.json` |
| | `reference_values()` | Donne à chaque commande la médiane et l'écart de sa région, ou ceux du repli global |
| | `stat_deviations()` | Calcule les deux écarts et `score_stat` ; vide si non éligible |
| `03_fit_stat_rule.py` | `load_training_orders()` | Lit **seulement** l'apprentissage et applique les mêmes fonctions que le subscriber (`add_delivery_features`, `assess_quality`) |
| | `fit_rule()` | Référence globale, références régionales, liste des régions en repli avec leur motif |
| | `run_checks()` | Huit contrôles bloquants |

La fonction de score est dans `common/detectors.py` et non dans le script 03 : le script 05
(seuils) et le subscriber (notation en ligne) appelleront **la même fonction**, donc une
commande reçoit le même score hors ligne et en ligne.

## 5. Résultats (exécution du 2026-12-10)

- 57 917 commandes d'apprentissage, **toutes éligibles**, aucune sans région.
- 26 régions avec une référence propre, 1 en repli (RR, 21 commandes).

| Référence | Commandes | Durée médiane (j) | Écart abs. médian (j) | Ratio médian | Écart abs. médian |
| --- | --- | --- | --- | --- | --- |
| **Globale** | 57 917 | 11,17 | 4,17 | 0,223 | 0,107 |
| SP | 23 575 | 8,03 | 3,05 | 0,187 | 0,086 |
| RJ | 7 563 | 12,62 | 4,43 | 0,229 | 0,107 |
| MG | 6 999 | 11,09 | 3,15 | 0,236 | 0,106 |
| RS | 3 333 | 14,04 | 4,24 | 0,248 | 0,112 |
| PR | 2 975 | 11,34 | 3,35 | 0,246 | 0,122 |
| SC | 2 216 | 14,35 | 4,54 | 0,242 | 0,115 |
| BA | 1 928 | 17,05 | 4,64 | 0,282 | 0,133 |
| ES | 1 233 | 13,74 | 4,15 | 0,249 | 0,109 |
| GO | 1 212 | 14,46 | 3,76 | 0,245 | 0,117 |
| DF | 1 199 | 12,87 | 3,96 | 0,239 | 0,114 |
| PE | 952 | 16,84 | 4,94 | 0,331 | 0,166 |
| CE | 769 | 18,21 | 4,72 | 0,323 | 0,166 |
| PA | 602 | 20,99 | 5,86 | 0,337 | 0,188 |
| MT | 553 | 16,95 | 4,09 | 0,268 | 0,128 |
| MA | 468 | 19,21 | 4,75 | 0,383 | 0,193 |
| MS | 419 | 13,99 | 3,86 | 0,234 | 0,106 |
| PB | 314 | 19,01 | 5,80 | 0,354 | 0,197 |
| RN | 301 | 17,05 | 5,05 | 0,305 | 0,147 |
| PI | 295 | 16,31 | 4,91 | 0,334 | 0,157 |
| AL | 251 | 23,45 | 7,24 | 0,315 | 0,172 |
| SE | 221 | 19,31 | 4,72 | 0,346 | 0,175 |
| RO | 166 | 17,64 | 3,66 | 0,398 | 0,199 |
| TO | 161 | 16,02 | 3,99 | 0,298 | 0,142 |
| AM | 88 | 25,92 | 8,20 | 0,365 | 0,191 |
| AC | 62 | 18,61 | 4,55 | 0,379 | 0,214 |
| AP | 41 | 24,05 | 5,45 | 0,330 | 0,140 |
| RR | 21 | repli global | | | |

Distribution du score sur l'apprentissage (à titre descriptif ; le seuil sera fixé sur la
validation) :

| Médiane | 90e percentile | 98e percentile | 99e percentile | Maximum | Score égal à 0 |
| --- | --- | --- | --- | --- | --- |
| 0,662 | 3,239 | 6,265 | 8,089 | 40,239 | 14 783 commandes |

Parmi les 2 % de scores les plus élevés (1 159 commandes), l'écart de **ratio de fret** est
le plus grand pour 781 commandes, l'écart de **durée** pour 378.

## 6. Contrôles

| Contrôle | Résultat |
| --- | --- |
| Seules des commandes d'apprentissage sont lues | OK |
| Seules des commandes éligibles servent à la référence | OK |
| Effectifs régionaux + repli + région absente = total | OK |
| Toute région avec référence propre a au moins 30 commandes | OK |
| Toutes les dispersions utilisées sont strictement positives | OK |
| Chaque commande éligible a un score | OK |
| Aucun score négatif | OK |
| Allonger la durée de 10 jours ne fait jamais baisser le score | OK |
| Deux exécutions donnent un fichier identique (même empreinte SHA-256) | OK |

Cas limites vérifiés à part : commande à la médiane de SP → 0 ; région absente ou RR →
référence globale ; région inconnue avec une durée égale à la médiane globale + 1,4826 × écart
absolu médian → score 1,000 ; commande non éligible → score vide ; commande typique de l'AM →
score 0,001.

## Points clés

- **Référence locale.** Chaque commande est comparée aux commandes de sa région : une
  livraison de 20 jours est longue pour São Paulo, normale pour l'Amazonas.
- **Statistiques robustes.** La médiane et l'écart absolu médian bougent très peu quand
  quelques commandes ont des valeurs extrêmes ; la moyenne et l'écart-type seraient tirés
  vers ces valeurs et masqueraient les cas atypiques.
- **Repli global.** En dessous de 30 commandes, la référence d'une région serait trop
  instable : la région utilise la référence globale. Seule RR est concernée, et la commande
  sans région suit la même règle ; aucune région n'est inventée.
- **Score à sens unique.** Le score monte avec une durée plus longue ou un fret plus lourd que
  d'habitude ; il vaut 0 pour une commande rapide ou au fret léger, et reste vide pour une
  commande non évaluée.
- **Séparation des périodes.** La référence vient uniquement de l'apprentissage ; le seuil
  viendra de la validation ; le test ne servira qu'au bilan.
- **Une seule fonction de score.** `stat_deviations()` sera utilisée à l'identique par la
  calibration des seuils et par le subscriber.
