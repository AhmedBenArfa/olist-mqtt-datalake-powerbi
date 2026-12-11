# Étape 10 — Scénario de test artificiel (injections)

*Projet « Livraisons et commandes atypiques » · 2026-12-11*

## Objectif

Sans étiquette d'anomalie, on ne peut pas savoir si une alerte « a raison ». Pour vérifier
que les détecteurs **réagissent** à des écarts connus, on fabrique une copie de la période de
test dans laquelle quelques commandes sont **altérées volontairement**, puis on la publie
comme un rejeu séparé (scénario `injecte`).

```
work/orders_split.parquet  (période test)
        |
        v
09_inject_alterations.py  --->  work/orders_test_injecte.parquet        (copie publiée)
                          --->  reference/injections_reference.parquet  (altérations)
```

| Élément | Contenu |
| --- | --- |
| **Entrée** | `work/orders_split.parquet`, lignes de la période `test` uniquement |
| **Sorties** | Copie altérée à publier ; référence des injections ; résumé `reference/injections_resume.json` |
| **Paramètres** | `injection.share` 0,01 ; `injection.freight_factor` 5 ; `injection.delay_days` 15 ; graine 42 |

## 1. Les deux altérations

| Type | Modification | Ce qu'elle simule |
| --- | --- | --- |
| `fret_multiplie` | Fret de la commande × 5 | Des frais de transport anormalement élevés |
| `livraison_retardee` | Date de livraison + 15 jours | Une livraison anormalement longue |

Seule la colonne visée change. La durée, le ratio de fret et le retard ne sont **pas** écrits
dans la copie : le subscriber les recalcule à partir du message, exactement comme pour une
commande réelle.

## 2. La décision prise : moitié-moitié (point ouvert 7)

194 commandes altérées (1 % des 19 385 commandes éligibles de test), **97 de chaque type**.
Avec deux groupes de même taille, la part d'altérations signalées se compare directement
d'un type à l'autre ; un tirage au sort du type aurait donné des groupes de tailles inégales.

## 3. Le tirage

- Les `order_id` éligibles sont **triés**, puis 194 sont tirés **sans remise** par un
  générateur NumPy initialisé avec la graine 42 : le résultat ne dépend pas de l'ordre de
  lecture, et il est identique à chaque exécution.
- Les 97 premiers tirés reçoivent le fret × 5, les 97 suivants le retard de 15 jours.
- La copie est retriée par **nouvelle** date de livraison, car le publisher rejoue dans
  l'ordre des livraisons : une commande retardée arrive plus tard dans le flux.

## 4. Pourquoi l'altération reste invisible au modèle

- La copie publiée a **exactement les mêmes colonnes** que la table d'origine : aucune
  colonne « injectée » ou « altérée ».
- Le message MQTT ne contient que les champs du contrat ; le subscriber note la commande
  sans savoir qu'elle est altérée.
- La liste des altérations vit **uniquement** dans `reference/`, lue seulement par
  l'évaluation (script 10).
- Le scénario `injecte` a son propre `run_id` et sa propre partition : il n'entre jamais
  dans l'export Power BI.

## 5. Le code

| Fonction | Rôle |
| --- | --- |
| `draw_alterations()` | Tirage reproductible des commandes et de leur type |
| `apply_alterations()` | Copie altérée, triée dans l'ordre du rejeu |
| `build_reference()` | Valeurs avant et après altération (fret, date, durée, ratio, retard), recalculées avec `common/features.py` |
| `run_checks()` | Dix contrôles bloquants |

## 6. Résultats (exécution du 2026-12-11)

| Type | Commandes | Avant (médiane) | Après (médiane) | Commandes en retard avant → après |
| --- | --- | --- | --- | --- |
| `fret_multiplie` | 97 | fret 17,17 ; ratio 0,220 | fret 85,85 ; ratio 1,101 | 4 → 4 |
| `livraison_retardee` | 97 | durée 7,52 j | durée 22,52 j | 8 → 64 |

Un retard de 15 jours ne rend pas toutes les commandes « en retard » : 33 des 97 restent
livrées au plus tard le jour promis, car Olist annonçait souvent des délais larges. C'est une
raison de plus pour ne pas confondre retard et anomalie.

## 7. Contrôles

| Contrôle | Résultat |
| --- | --- |
| Seules des commandes de test sont lues | OK |
| 194 altérations, 97 de chaque type, commandes distinctes | OK |
| Mêmes commandes et mêmes colonnes dans la copie | OK |
| Commandes non tirées strictement identiques | OK |
| Pour une altération du fret, seul le fret change ; pour un retard, seule la date de livraison change | OK |
| Aucune colonne signalant l'injection dans la copie | OK |
| Référence complète (une ligne par altération) | OK |
| Deux exécutions donnent des fichiers identiques (même empreinte SHA-256) | OK |

## Points clés

- **Tester sans étiquette.** On ne sait pas quelles commandes réelles sont anormales, mais on
  sait exactement lesquelles on a altérées : on mesure si les détecteurs les signalent.
- **Altération invisible.** Ni la copie ni le message ne disent quelles commandes sont
  altérées ; seule la référence, à part, le sait.
- **Reproductible.** Graine fixe et tirage sur des identifiants triés : mêmes commandes, même
  type, à chaque exécution.
- **Deux groupes égaux.** 97 commandes par type pour comparer la sensibilité des méthodes à
  chaque type d'écart.
