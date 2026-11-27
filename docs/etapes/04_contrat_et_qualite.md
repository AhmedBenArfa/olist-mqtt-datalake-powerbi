# Étape 4 — Contrat du message et règles de qualité

*Projet « Livraisons et commandes atypiques » · 2026-11-27*

## Objectif

Fixer **ce que contient un message MQTT** et **ce que le subscriber fait de chaque message
reçu**. Tout est dans `scripts/common/quality.py`, partagé par le publisher et le subscriber
pour qu'ils parlent exactement la même langue.

## 1. Le contrat du message

Un message = un objet JSON = **une commande livrée déjà agrégée**, avec uniquement des
informations connues à la fin de la livraison.

| Champ | Type | Origine | Remarque |
| --- | --- | --- | --- |
| `event_id` | texte | calculé | `run_id:order_id`, ex. `test_parcours:3dfab376…` |
| `run_id` | texte | argument | Identifie le rejeu ; sert aussi de nom de dossier |
| `scenario` | texte | argument | `natif` ou `injecte` |
| `order_id` | texte | orders | Clé de la commande |
| `published_at` | horodatage UTC ISO 8601 | horloge | Heure **réelle** d'émission |
| `order_purchase_timestamp` | `AAAA-MM-JJ HH:MM:SS` | orders | Valeur d'origine |
| `order_delivered_customer_date` | `AAAA-MM-JJ HH:MM:SS` | orders | Valeur d'origine ; ordonne le rejeu |
| `order_estimated_delivery_date` | `AAAA-MM-JJ HH:MM:SS` ou nul | orders | Date promise |
| `customer_state` | texte ou nul | customers | Région |
| `items_price_sum` | nombre ou nul | agrégat | Somme des prix |
| `freight_sum` | nombre ou nul | agrégat | Somme du fret |
| `n_items` | entier ou nul | agrégat | Nombre d'articles |

**Pourquoi `event_id = run_id:order_id`** : il est **déterministe**. Si le même message
arrive deux fois (doublon de transport), il a le même `event_id`, et Silver ne le garde
qu'une fois. Dans un autre rejeu, la même commande a un autre `event_id` : les rejeux ne se
mélangent pas.

Ce qui n'est **jamais** dans le message : la colonne `periode`, tout indicateur d'injection,
`seller_id`.

## 2. Trois niveaux de qualité à ne jamais confondre

| Niveau | Quand | Où va le message | Effet |
| --- | --- | --- | --- |
| **Rejet** | On ne peut pas lire le message | Bronze **et** `bronze/rejets/` avec un motif | N'entre pas en Silver ; le flux continue |
| **Non éligible** | Le message est lisible, mais une variable est absente ou incohérente | Silver, `quality_status = non_eligible` + motif | Ligne conservée ; **score vide** |
| **Éligible** | Tout le reste | Silver, `quality_status = ok` | La commande sera notée |

La différence clé : un rejet concerne **la forme** du message, la non-éligibilité concerne
**le contenu** d'une commande. Une commande non évaluée n'est pas une commande « normale ».

### Motifs de rejet (`parse_message`)

Contrôlés dans cet ordre ; le premier problème trouvé donne le motif.

| Motif | Exemple |
| --- | --- |
| `encodage_illisible` | Octets qui ne sont pas du texte UTF-8 |
| `json_illisible` | `ceci n'est pas un message JSON` |
| `structure_invalide` | Un JSON valide mais qui n'est pas un objet, ex. `[1, 2]` |
| `champ_obligatoire_absent:<champ>` | `event_id`, `run_id`, `scenario` ou `order_id` manquant ou vide |
| `type_illisible:<champ>` | `order_id` numérique, date au format `01/10/2017`, montant `"cent euros"` |
| `scenario_inconnu` | `scenario` différent de `natif` / `injecte` |
| `run_id_invalide` | Caractères autres que lettres, chiffres, `-` et `_` (ex. `../x`) |

`scenario` est traité comme obligatoire, en plus des trois champs de la consigne : sans lui,
on ne saurait pas dans quel dossier ranger la commande (natif ou injecté ne doivent jamais se
mélanger). `run_id` est filtré parce qu'il devient un nom de dossier : un `run_id` comme
`../x` pourrait écrire en dehors du Data Lake.

### Motifs de non-éligibilité (`assess_quality`)

Conditions d'éligibilité, toutes requises : dates d'achat et de livraison présentes ;
livraison non antérieure à l'achat ; au moins un article ; montants finis et non négatifs ;
valeur des articles strictement positive. Le **premier** motif rencontré est retenu :

| Ordre | Motif | Condition |
| --- | --- | --- |
| 1 | `date_achat_absente` | Date d'achat vide |
| 2 | `date_livraison_absente` | Date de livraison vide |
| 3 | `livraison_avant_achat` | Livraison antérieure à l'achat |
| 4 | `sans_article` | `n_items` vide ou < 1 |
| 5 | `montant_non_fini` | Montant vide, infini ou « NaN » |
| 6 | `montant_negatif` | Valeur des articles ou fret < 0 |
| 7 | `valeur_articles_nulle` | Valeur des articles = 0 (ratio de fret impossible) |

`sans_article` passe avant `montant_non_fini` : une commande sans article a aussi des
montants vides, mais la vraie cause est l'absence d'article.

**Région absente** : la commande **reste éligible**, avec `region_known = 0`. La règle
statistique utilisera alors la référence globale. Aucune région n'est inventée.

## 3. Les fonctions de `quality.py`

| Fonction | Rôle |
| --- | --- |
| `make_event_id(run_id, order_id)` | Construit l'identifiant d'événement |
| `parse_message(octets)` | Renvoie `(enregistrement typé, None)` ou `(None, motif de rejet)` |
| `extract_partition(octets, "inconnu")` | Trouve `scenario` et `run_id` même pour un message rejeté, pour le ranger en Bronze ; `inconnu` si illisible |
| `records_to_frame(enregistrements)` | Assemble les messages valides en table typée (dates, entiers acceptant le vide) |
| `assess_quality(table)` | Ajoute `quality_status`, `quality_reason`, `region_known` |

## 4. Vérification

Dix-sept messages de test, chacun avec un défaut précis :

| Message | Résultat obtenu |
| --- | --- |
| Valide | `ok` |
| Région absente | `ok`, `region_known = 0` |
| Octets non UTF-8 | rejet `encodage_illisible` |
| Texte non JSON | rejet `json_illisible` |
| Liste JSON | rejet `structure_invalide` |
| Sans `order_id` | rejet `champ_obligatoire_absent:order_id` |
| `order_id` numérique | rejet `type_illisible:order_id` |
| `scenario = demo` | rejet `scenario_inconnu` |
| `run_id = ../x` | rejet `run_id_invalide` |
| Date `01/10/2017` | rejet `type_illisible:order_purchase_timestamp` |
| Prix en texte | rejet `type_illisible:items_price_sum` |
| Sans article | `non_eligible`, `sans_article` |
| Livraison avant achat | `non_eligible`, `livraison_avant_achat` |
| Prix total = 0 | `non_eligible`, `valeur_articles_nulle` |
| Fret négatif | `non_eligible`, `montant_negatif` |
| Montant NaN | `non_eligible`, `montant_non_fini` |
| Date de livraison absente | `non_eligible`, `date_livraison_absente` |

Les 17 résultats sont ceux attendus.

## Points clés

- **Trois niveaux distincts.** Un texte non JSON est rejeté (forme illisible) ; une commande
  livrée avant son achat est non éligible (contenu incohérent, conservée avec un motif) ; une
  commande complète et cohérente est éligible et sera notée.
- **`event_id` déterministe.** Construit à partir de `run_id` et `order_id`, il est identique
  pour toutes les réceptions d'une même commande dans un rejeu : un doublon se reconnaît à un
  `event_id` déjà vu.
- **Région absente.** L'absence de région n'empêche pas de calculer la durée ni le ratio de
  fret : la commande reste éligible avec `region_known = 0`, et la règle statistique
  utilisera la référence globale. Aucune région n'est inventée.
- **`run_id` filtré et `scenario` obligatoire.** Le `run_id` devient un nom de dossier : seuls
  les caractères sûrs sont acceptés. Le `scenario` détermine le dossier natif ou injecté : sans
  lui, les deux pourraient se mélanger.
