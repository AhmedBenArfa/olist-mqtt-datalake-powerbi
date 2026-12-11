# Étape 13 — Rapport Power BI

*Projet « Livraisons et commandes atypiques » · 2026-12-11*

## Objectif

Restituer aux responsables business ce que la chaîne a reçu et détecté : qualité de service,
frais de transport, commandes à examiner. Le rapport lit **uniquement** les exports Gold du
rejeu natif retenu (`natif_v1`, Isolation Forest) : aucune ligne du scénario injecté n'y entre.

| Élément | Contenu |
| --- | --- |
| **Entrées** | `datalake/gold/export/` : `fact_commandes.csv`, `dim_date_livraison.csv`, `dim_region.csv`, `comparaison_methodes.csv` ; `quality/hors_rejeu.csv` |
| **Sorties** | `powerbi/LivraisonsAtypiques.pbip` (rapport et modèle), `powerbi/theme/` (thème et fonds de page), `docs/mesures_dax.md` |
| **Contrôle** | Cartes du rapport comparées aux valeurs recalculées en Python par `run_checks.py` |

## 1. Ouvrir et actualiser le rapport

Le rapport est enregistré au **format projet** (`.pbip`) : le modèle et les pages sont des
fichiers texte, lisibles et versionnés dans Git, contrairement à un `.pbix` binaire.

| Situation | Action |
| --- | --- |
| Première ouverture | Double-clic sur `powerbi\LivraisonsAtypiques.pbip` |
| Projet copié sur un autre poste | Accueil > Transformer les données > Gérer les paramètres : `DossierProjet` = dossier du projet, puis Actualiser |
| Nouveau lot publié | Accueil > **Actualiser** : Power BI importe un instantané, il ne lit pas les fichiers en continu |

Deux paramètres seulement : `DossierProjet` (chemin des exports) et `DebutLotDemo`
(2018-08-27, premier jour du lot de démonstration).

## 2. Le modèle en étoile

| Table | Grain | Relation |
| --- | --- | --- |
| **FactCommandes** | Une commande livrée (94 810 lignes) | — |
| **DimDateLivraison** | Un jour, du 2016-10-11 au 2018-10-17 | Un à plusieurs vers le fait, sur `delivered_date` |
| **DimRegion** | Un `customer_state` | Un à plusieurs vers le fait, sur `customer_state` |
| **ComparaisonMethodes** | Une commande, décisions des deux méthodes | Reliée au fait par `order_id` |
| **HorsRejeu** | Une commande livrée sans date de livraison (8 lignes) | Aucune : hors du fait |
| **Mesures** | Table sans données, 44 mesures en six dossiers | — |

- **Le calendrier va jusqu'au 2018-10-17** alors que le rejeu principal s'arrête au 2018-08-26 :
  les commandes du lot de démonstration trouvent ainsi leur jour dès leur arrivée.
- **La période du découpage** (apprentissage, validation, test) est une colonne du calendrier :
  le segment « Période du découpage » isole le test, seule période où le taux d'alertes est un
  bilan honnête.
- **La règle statistique reste à part** (table ComparaisonMethodes) : un seul modèle alimente les
  mesures principales (invariant 13), mais la comparaison suit les mêmes segments.
- `order_id` est un identifiant : il n'est jamais sommé. Aucune dimension vendeur.

Colonnes ajoutées à l'import (Power Query) : ratio de fret par commande, statut de livraison
en texte (à l'heure, en retard, sans date promise), libellé de la décision, lot (rejeu principal
ou lot de démonstration), premier jour du mois, accord des deux méthodes. Le détail est dans
`docs/mesures_dax.md`.

## 3. Les cinq pages

| Page | Contenu | Question métier |
| --- | --- | --- |
| **Qualité de service** | 6 cartes (commandes, durée moyenne et médiane, ponctualité, retards, retard moyen) ; durée et ponctualité par mois ; durée par région ; tableau de ponctualité par région | Où le service se dégrade-t-il ? |
| **Frais et commandes à examiner** | 6 cartes (fret, ratio, fret moyen, évaluées, à examiner, taux d'alertes) ; ratio par mois ; taux d'alertes par région ; liste des commandes signalées triée par score | Quels cas analyser en priorité ? |
| **Fiche commande** (masquée, par extraction) | Décision, score et seuil ; valeurs de la commande ; repères de sa région (durée médiane, ratio, taux d'alertes) ; dates et traçabilité (`run_id`, version du modèle) | Pourquoi cette commande est-elle signalée ? |
| **Méthodes et contrôles** | Effectifs signalés par chaque méthode et par les deux ; accord ; taux de retard selon la décision ; taux d'alertes par mois des deux méthodes ; croisement alerte × retard ; effectifs de contrôle | Les méthodes concordent-elles ? Que vaut la comparaison au retard ? |
| **En direct : lot de démonstration** | Commandes reçues, à examiner, taux d'alertes, durée, ponctualité, fret ; commandes par jour et par région ; liste du lot | Que s'est-il passé pendant la démonstration ? |

Les deux premières pages répondent à l'énoncé. Les trois autres servent l'oral : expliquer une
alerte, défendre la méthode, montrer la chaîne en fonctionnement.

**Pour ouvrir la fiche d'une commande** : sur la liste « Commandes à examiner » (ou celle du lot),
clic droit sur une ligne > **Extraire** > Fiche commande. Le bouton en haut à droite revient à la
page de départ.

Vocabulaire prudent dans tout le rapport : « commande à examiner », « profil atypique » ; la
page Fiche commande rappelle qu'une alerte n'est ni une erreur ni une faute.

## 4. Thème et mise en page

- **Thème** `theme_livraisons.json` : marine pour le bandeau et les en-têtes de tableaux, bleu
  pour la première série, orange pour la seconde. Les huit couleurs de séries ont été vérifiées
  pour le daltonisme (écart minimal entre couleurs voisines 10,8 en vision protan).
- **Fonds de page** (2560 × 1440) : bandeau avec colis et tracé de tournée, bande blanche des
  segments, pied de page avec la source, la licence et la signature « Groupe Ahmed Ben Arfa ».
- **Grille commune** : bandeau, segments, six cartes, puis deux rangées de visuels ; les mêmes
  segments au même endroit sur chaque page d'analyse.

## 5. Vérification des mesures

Les 44 mesures sont écrites dans `docs/mesures_dax.md`, avec leur dénominateur. Relevé du
2026-12-11, sans segment :

| Mesure | Python (`run_checks.py`) | Power BI |
| --- | --- | --- |
| Commandes livrées | 94 810 | 94 810 |
| Durée moyenne / médiane | 12,5982 / 10,2577 j | 12,6 / 10,3 |
| Taux de livraison à l'heure | 93,27 % | 93,3 % |
| Commandes en retard ; retard moyen | 6 379 ; 10,5518 j | 6 379 ; 10,6 |
| Fret total ; ratio de fret | 2 159 286,46 ; 16,60 % | 2 159 286,46 ; 16,6 % |
| Commandes signalées ; taux d'alertes | 1 323 ; 1,40 % | 1 323 ; 1,40 % |
| Signalées par la règle ; par les deux | 1 489 ; 482 | 1 489 ; 482 |
| Commandes hors rejeu | 8 | 8 |

Toutes les valeurs relevées sont identiques. La colonne de la période de test reste à relever
avec le segment « Période du découpage = test » (références Python : 17 725 commandes, 272
signalées, 1,53 %).

## 6. Le lot de démonstration

La page « En direct » est **vide avant la démonstration** : le rejeu principal s'arrête la
veille du 2018-08-27. Pendant la soutenance :

```powershell
# terminal 1 : broker ; terminal 2 : subscriber ; terminal 3 :
.\env\Scripts\python.exe scripts\06_publisher.py --config config\config.json --scenario natif --run-id natif_v1 --from-date 2018-08-27 --rate 20
```

Les 1 660 commandes du lot passent par Mosquitto, sont notées par le subscriber et ajoutées à
`fact_commandes.csv` ; un clic sur **Actualiser** les fait apparaître. Le lot ne se publie
qu'**une fois** : republié, il serait reconnu comme doublon et écarté de Silver. Les répétitions
se font sur une copie du dossier du projet.

## 7. Difficultés rencontrées

| Constat au premier affichage | Correction |
| --- | --- |
| Fond de page absent, titre blanc invisible | Image de fond déclarée de nouveau sur chaque page |
| Cartes multi-valeurs vides | Remplacées par des cartes classiques, une par mesure |
| Segments coupés en bas | Bande des segments agrandie à 60 points |
| Trois régions visibles sur 27, avec barre de défilement | Graphiques par région en colonnes étroites |
| Ponctualité faussée par les commandes sans date promise | Comptage sur la colonne texte `statut_livraison` : en DAX, une valeur vide est égale à 0 |

Les deux courbes mensuelles les plus étroites (pages Frais et Méthodes) gardent une barre de
défilement horizontale : sans incidence sur les valeurs.

## Points clés

- **Un seul modèle et un seul rejeu natif** alimentent le rapport ; la règle statistique est
  visible à part, pour la comparaison et l'explication des alertes.
- **Trois dénominateurs distincts** : commandes livrées, commandes avec date promise, commandes
  évaluées. Chaque taux utilise le bon.
- **Les cartes sont vérifiées** contre les valeurs recalculées en Python sur Gold : identiques.
- **Power BI importe un instantané** : après le lot de démonstration, il faut cliquer sur
  Actualiser ; le calendrier prolongé accueille les nouvelles dates.
- **Le taux d'alertes se lit sur la période de test** (1,53 %), seule période jamais utilisée
  pour régler les modèles et les seuils.
