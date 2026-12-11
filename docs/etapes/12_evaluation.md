# Étape 12 — Évaluation sur la période de test

*Projet « Livraisons et commandes atypiques » · 2026-12-11*

## Objectif

Mesurer ce que font les deux méthodes sur des commandes **jamais utilisées** pour les régler,
avec des seuils **déjà figés** (version `v1`, calibrée le 2026-12-10). Rien n'est réajusté
après cette lecture.

```powershell
.\env\Scripts\python.exe scripts\10_evaluate.py --config config\config.json --run-id-injecte injecte_v1
```

| Élément | Contenu |
| --- | --- |
| **Entrées** | Gold `natif_v1` (période de test), Gold `injecte_v1`, `reference/injections_reference.parquet`, manifeste, seuils |
| **Sorties** | `results/evaluation.json`, `evaluation_alterations.csv`, `evaluation_croisement_retard.csv`, `cas_examines.csv` |

## 1. Pourquoi pas de précision, de rappel ni de F1

Ces indicateurs supposent de savoir quelles commandes sont **vraiment** anormales. La base ne
le dit pas, et le retard n'est **pas** une étiquette d'anomalie (une commande peut être en
retard et ordinaire, ou atypique et à l'heure). L'évaluation repose donc sur quatre lectures :

| Indicateur | Question | Données |
| --- | --- | --- |
| Part des altérations signalées | Les méthodes réagissent-elles à des écarts connus ? | Scénario injecté |
| Taux de signalement natif | Quelle charge d'examen réelle ? | Test natif |
| Accord des méthodes | Repèrent-elles les mêmes commandes ? | Test natif |
| Croisement alerte × retard | Les alertes sont-elles liées au retard ? (descriptif) | Test natif |

## 2. Le test natif

Période de test du rejeu `natif_v1` : commandes livrées du **2018-06-08 au 2018-08-26**, soit
**17 725** commandes, toutes évaluées. Les 1 660 commandes livrées après le 2018-08-26 sont
réservées au lot de démonstration (étape 11) et ne sont pas dans ce bilan.

| Méthode | Signalées | Taux de signalement (signalées / évaluées) |
| --- | --- | --- |
| Règle statistique | 238 | 1,34 % |
| Isolation Forest | 272 | 1,53 % |

Les deux taux sont **sous** le budget de 2 % visé sur la validation : la période de test
s'écarte moins des références que la période de validation. Le seuil n'est pas corrigé pour
autant.

**Accord des deux méthodes** :

| Signalée par | Commandes |
| --- | --- |
| Les deux | 84 |
| La règle statistique seule | 154 |
| Isolation Forest seul | 188 |
| Aucune | 17 299 |

## 3. Le scénario injecté

Rejeu `injecte_v1` : les 19 385 commandes de test, dont 194 altérées (97 par type, étape 10),
toutes reçues et évaluées.

| Altération | Méthode | Signalées / altérées | Part | Score médian des altérées | Seuil |
| --- | --- | --- | --- | --- | --- |
| Fret × 5 | Règle statistique | 44 / 97 | 45,4 % | 5,60 | 7,05 |
| Fret × 5 | Isolation Forest | 61 / 97 | 62,9 % | 0,657 | 0,640 |
| Livraison + 15 jours | Règle statistique | 3 / 97 | 3,1 % | 2,55 | 7,05 |
| Livraison + 15 jours | Isolation Forest | 4 / 97 | 4,1 % | 0,455 | 0,640 |

Point de comparaison : parmi les commandes **non altérées** du même rejeu, 1,39 % sont
signalées par la règle et 1,51 % par Isolation Forest.

**Lecture.**

- **Fret × 5** : les deux méthodes réagissent nettement (45 à 63 % signalées, contre environ
  1,5 % sans altération) ; Isolation Forest est la plus sensible.
- **Livraison + 15 jours** : les deux méthodes ne réagissent presque pas (3 à 4 %). Un retard de
  15 jours porte la durée médiane des commandes altérées de 7,5 à 22,5 jours ; c'est long, mais
  ces durées existent couramment dans les données (le 99e percentile d'apprentissage est de
  44 jours, et plusieurs régions ont une médiane au-delà de 20 jours). Avec un budget de 2 %
  d'alertes, les seuils sont placés au-dessus de ces durées : l'écart reste sous le seuil.
- Ce constat est **une limite à rapporter**, pas un réglage à faire : modifier les seuils
  après avoir vu le test rendrait le bilan trompeur.

## 4. Croisement alerte × retard (test natif, descriptif)

| Méthode | Décision | À l'heure | En retard | Part en retard |
| --- | --- | --- | --- | --- |
| Règle statistique | Signalée | 191 | 47 | 19,7 % |
| Règle statistique | Non signalée | 16 718 | 769 | 4,4 % |
| Isolation Forest | Signalée | 232 | 40 | 14,7 % |
| Isolation Forest | Non signalée | 16 677 | 776 | 4,4 % |

Les commandes signalées sont plus souvent en retard que les autres, mais **la grande majorité
des commandes signalées sont à l'heure**, et la grande majorité des retards ne sont pas
signalés. Alerte et retard mesurent deux choses différentes : l'alerte repère un profil
atypique (souvent un fret élevé), le retard compare à la date promise.

## 5. Le choix du modèle pour Power BI (point ouvert 6)

**Isolation Forest**, retenu le 2026-12-11 :

- plus sensible aux deux altérations (62,9 % contre 45,4 % sur le fret ; 4,1 % contre 3,1 % sur le
  retard) ;
- taux d'alertes natif plus proche du budget de 2 % (1,53 % contre 1,34 %) ;
- la règle statistique reste disponible dans `comparaison_methodes.csv`, et elle aide à
  expliquer une alerte (durée ou ratio de fret au-dessus de l'habitude de la région).

## 6. Les cas à examiner (`results/cas_examines.csv`)

Vingt commandes de la période de test, notées par Isolation Forest :

- les **10 scores les plus élevés** (de 0,7132 à 0,7254, toutes signalées) ;
- **10 commandes évaluées tirées au hasard** parmi les autres (graine 42), toutes non signalées.

Colonnes : groupe, `order_id`, score, décision, durée, région, valeur, fret, ratio de fret,
nombre d'articles, retard, jours de retard, et une colonne **`classement` vide** à remplir par
le groupe (justifiable / suspect / incertain).

## 7. Garde-fous de la démarche

| Règle | Vérification |
| --- | --- |
| Seuils figés avant le test | `thresholds.json` daté du 2026-12-10 ; `run_checks.py` vérifie qu'il précède tous les fichiers de résultats sur le test |
| Aucun ajustement après lecture | Modèles et seuils inchangés : leurs empreintes sont contrôlées au démarrage du subscriber |
| Indicateur d'injection hors modèle | La référence des injections n'est lue que par `10_evaluate.py` |

## Points clés

- **Évaluer sans étiquette.** Sensibilité à des altérations connues, charge d'alertes, accord
  des méthodes et croisement descriptif avec le retard remplacent la précision et le rappel,
  qui exigeraient de vraies étiquettes.
- **Fret : bien repéré ; retard de 15 jours : peu repéré.** Avec 2 % d'alertes, les seuils sont
  au-dessus de durées fréquentes au Brésil ; c'est une limite constatée, et rien n'a été
  recalibré après lecture du test.
- **Alerte ≠ retard.** Les commandes signalées sont un peu plus souvent en retard, mais la
  plupart sont à l'heure : une alerte invite à examiner une commande, elle ne désigne pas une
  faute.
- **Isolation Forest retenu**, la règle statistique restant disponible pour la comparaison et
  l'explication des cas.
