# L16.F.B — Corrections fonctionnelles et ergonomiques

Phase locale : aucun déploiement sur la pile principale, aucun push. Les corrections sont vérifiées par tests
unitaires, par un build réel (`tsc` + `vite build`) et par Chrome en TLS strict (CA local approuvé, aucune option
d'ignorance de certificat). Le nouveau build du portail est servi **dans le navigateur de test uniquement**
(interception des fichiers statiques de l'origine du portail) au-dessus du **vrai backend** de la pile principale,
en lecture seule : aucune donnée n'a été modifiée.

## Matrice des défauts (15 d'origine + 2 trouvés en T7)

| # | Prio | Sujet | Résultat |
|---|------|-------|----------|
| 1 | P1 | Historique vidéo : id éclaté, débordement | Corrigé : id court copiable, tableau défilant ; débordement mobile 247 px → 0 |
| 2 | P1 | Historique sans pagination ni filtre | Corrigé : pages de 10, filtre simulation / physique non vérifiée, note de provenance |
| 3 | P1 | Jeux MVTec indistinguables | Corrigé : « mvtec_ad · bottle » |
| 4 | P1 | Rapport MS03 en clés anglaises | Corrigé : libellés français (`keyLabel`, `valueLabel`) |
| 5 | P1 | Quality Intelligence en valeurs brutes | Corrigé (mêmes libellés) |
| 6 | P1 | Catalogue mélangé | Corrigé : sections MVTec / personnalisés / qualification repliée ; classes du détecteur signalées comme telles ; aucune qualification inventée (Screw reste « Diagnostic · NO-GO ») |
| 7 | P1 | 404 vs catalogue vide | Corrigé côté portail : trois états distincts. Limite : la ligne 404 reste dans la console du navigateur (changer l'API n'était pas dans le périmètre) |
| 8 | P2 | Formulaire d'import | Corrigé ; débordement mobile 85 px → 0 |
| 9 | P2 | Formats et calibration | Corrigé : décimales françaises, colonne « Tranche » expliquée, message Evidently explicite |
| 10 | P2 | Sessions MS07 non bornées | Corrigé : pages de 10, comptes désactivés masqués par une case |
| 11 | P2 | Conversations de qualification en tête | Corrigé : 5 affichées + « Afficher toutes… » (aucune suppression) |
| 12 | P2 | Logo de connexion absent | Non reproduit : le logo est chargé (largeur 40 px) ; la première capture était trop précoce |
| 13 | P2 | Tableau de bord vide en source Qualification | Non corrigé : le bandeau de périmètre indique déjà la source ; changer la source par défaut est une décision produit |
| 14 | P2 | Mélange français / anglais | Corrigé pour les rôles et statuts. Conservés volontairement : les noms de produit « Quality Intelligence », « Data Studio », « ML Studio », « Active Learning » (décision de nommage à prendre) |
| 15 | P2 | Page Live toujours montée | Sans objet : elle est masquée (`hidden`), donc absente de l'arbre d'accessibilité |
| 16 | P2 | Historique vide sans la source active (T7) | Corrigé : le message nomme la source et propose d'en changer |
| 17 | P2 | ML Studio : statuts anglais bruts (T7) | Corrigé : Évalué, Déployé, Déploiement, Retour arrière… |

Bilan : 13 corrigés, 1 non reproduit, 1 sans objet, 1 non corrigé (décision), 1 partiel (noms de produit).

## Limites vidéo, équité, PDF

- **Limites** : `MS02_LIVE_STREAMS` (3 par défaut, 1 à 6) et `MS02_CONCURRENT_ANALYSES` (2 par défaut) sont configurables.
  Un 4e flux reçoit `stream_capacity_reached` (message explicite dans le portail) et libère son emplacement à la fermeture.
- **Équité** (3 flux, 2 analyses, 14 images chacun, 3 mesures) : images analysées [6,6,7], [7,8,4], [3,10,6] ;
  images écartées explicitement [8,8,7], [7,6,10], [11,4,8]. Aucun flux n'est affamé, mais la répartition n'est
  pas stricte (jusqu'à environ 3×). Une file équitable est une amélioration possible, non faite sans décision.
- **PDF MS06** : bytecode précompilé (60 fichiers `.pyc`), erreurs classées (délai, mémoire, signal → 503
  `document_busy` ; fichier illisible → 422), journalisation sans aucun contenu de document, délai de 5 s inchangé.
  4 lectures parallèles : 0,34 s au maximum (1,4 à 1,6 s à froid auparavant).

## Tests

- Frontend : 47/47 (dont 8 nouveaux) ; build `tsc` + `vite` réussi (image `vq360-frontend:fb`).
- MS02 : 50 tests (nouveaux + suivi live + vision), ruff propre.
- MS06 : 38 tests (29 existants + 9 nouveaux), ruff propre ; image `vq360-ms06:fb`.
- Rôles (Chrome) : navigation inchangée — administrateur 11, opérateur 6, responsable qualité 8, ingénieur ML 7,
  ingénieur données 3, lecteur 3. Aucun débordement horizontal (bureau, tablette 820 px, mobile 390 px).
  Seule erreur console : le 404 connu sur Data Studio.

## Captures

`evidence/l16fb/screens/` (après) ; avant : `evidence/l16fa/screens/` (ces deux dossiers sont ignorés par Git).

## Non fait / décisions

- Aucune pile isolée démarrée : RAM libre inférieure au plancher de 8 Gio avec la pile principale active.
  Les tests MS02 et MS06 passent dans leurs images, sans pile.
- Rien n'est déployé : la pile principale reste en net14 / net13 / net12 / net11 ; le déploiement des nouvelles
  images demande votre GO.
- Décisions : source par défaut du tableau de bord, noms de produit en anglais, file équitable des analyses.
