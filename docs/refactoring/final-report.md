# FINAL — Déploiement groupé et clôture (LOT A + B + C)

Base : `3db13827`. Aucun push. Périmètre strictement limité à MS06 et au portail.

## 1. Versions déployées
| Service | Avant | Maintenant | Sauvegarde / rollback |
|---|---|---|---|
| Portail (`vq360-frontend`) | `net19` (`c0944e1f7c98`) | **`net20`** (`d67c62c94990`) | étiquette `pre-final-20270101` (même image) |
| Assistant MS06 (`vq360-ms06`) | `net16` (`019cd54edb96`) | **`net20`** (`cb3751f38556`) | étiquette `pre-final-20270101` (même image) |
| MS01 à MS05, MS07, registre, workbench (`net18`), observabilité | inchangés | inchangés | — |

Les deux images sont construites depuis les `Dockerfile` suivis dans Git. `l15c_stack.py` porte deux étiquettes dédiées (`L15C_PORTAL_TAG`, `L15C_ASSISTANT_TAG`, défaut `net20`) pour que MS06 bouge sans MS02. Seuls les deux conteneurs ont été recréés ; la comparaison des autres conteneurs avant/après est identique. Aucun volume, modèle ni donnée touché.

## 2. Tests préalables
- MS06 : **47 tests sur 47** via `tools/ci/service_tests.py ms06` (environnement officiel, dont les 3 tests PDF).
- Frontend : `tsc` 0 erreur, **80 tests sur 80**, build (réussi dans la construction Docker de l'image).

## 3. Assistant IA réel (Qwen3-VL 2B chargé, aucune interception, Chrome TLS strict)
| Question | Latence | Résultat |
|---|---|---|
| Q1 produits et modèles | 5,2 s | 3 tableaux ; 5 produits métier, 2 sans modèle ; 13 fixtures QA exclues |
| Q2 Bottle | 14,6 s | PatchCore 1,000 · PaDiM 0,981 · baseline 0,967 ; explique le candidat déployé et précise que le motif rédigé n'est pas dans cette consultation |
| Q4 alertes | 7,2 s | 3 alertes ouvertes avec cause, ancienneté, action |
| Q5 inspections | 3,1 s | 40 inspections : aucune n'a de verdict humain ; 16 prioritaires (Vis 15, Bouteille 1) |
| Q3a image, sans produit | 70,9 s (premier appel VLM à froid) | observations visuelles ; aucun produit deviné, aucun modèle spécialisé lancé, aucune anomalie établie |
| Q3b image, produit Bouteille | 5,3 s | score 3,3128 contre seuil 1,7146 : « anomalie possible, à faire vérifier » |

Contrôles : 0 fuite de fixture QA, 0 texte « éléments renvoyés » ou JSON brut, preuves techniques repliées, **7 empreintes SHA-256 distinctes** présentes dans l'historique, abstention conservée, aucune métrique absente des sources.
**Limite constatée :** sur une question sans mot-clé (« Fais un état des lieux du produit bottle »), le modèle de 2 milliards de paramètres n'a choisi que l'outil produits : la réponse est exacte mais pauvre. Le choix d'outils par Qwen reste modeste ; les mots de la question le complètent. Non corrigé (non bloquant).

## 4. Portail réel (Chrome, TLS strict, zoom 100 %, sans interception)
- **11 pages × 6 rôles** : administrateur 11, responsable qualité 8, ingénieur ML 7, opérateur 6, ingénieur données 3, lecteur 3 ; 0 débordement, 0 alerte d'erreur, 0 erreur de console, 0 réponse d'erreur (hors 404 attendu de Data Studio).
- Inspection image (Bouteille) : score et seuil affichés, 1,1 s à chaud, aucune conformité affirmée.
- Vidéo simulée (20 s, 8 images/s envoyées, rien n'est persisté : l'enregistrement MS01 est volontairement bloqué) : bandeaux « SIMULATION » ; 4,9 images/s traitées, latence serveur 124 ms, aller-retour p95 286 ms, **0 image abandonnée**.
- Historique (100 lignes) et Active Learning : chargés sans erreur ; réserve de provenance visible.
- Administration, écritures **sur un compte QA dédié** `qa-final-20270102` : création, changement de rôle (confirmation), connexion avec ce compte (6 pages d'opérateur, ni matrice ni clés), révocation d'une de ses sessions (4 actives puis 3, confirmation), désactivation par l'administrateur (confirmation). Les 6 comptes opérationnels sont restés actifs. Le compte QA reste **désactivé** (un compte ne se supprime pas).
- Les clés d'API n'ont été que listées ; aucun secret affiché.

## 5. Non-régression
24 conteneurs sains ; `check` ok ; 11 cibles Prometheus sur 11 ; 35 fichiers gelés identiques ; autres projets inchangés ; 0 erreur dans les journaux MS06. **150 scores non rejoués** (RAM libre 4,3 Gio, sous les 8 Gio) : réserve maintenue, aucun service d'inférence modifié.

## Verdict des 12 modules
Vue d'ensemble, Catalogue, Inspection image, Inspection en direct (simulation), Historique, Active Learning, Quality Intelligence, Qualité prédictive, Data Studio, ML Studio, Assistant IA, Administration : **GO**, avec les réserves ci-dessous.

## Réserves restantes
- **Scientifiques (inchangées)** : Screw reste en revue humaine obligatoire et NO-GO ; la qualité prédictive est NO-GO ; aucune validation physique ni webcam réelle ; la simulation n'est pas une validation.
- **Provenance** : ré-analyses de qualification comptées comme opérationnelles ; séparation fiable demande un marqueur d'origine côté MS01 ou MS05.
- **Assistant** : planification par Qwen limitée (voir ci-dessus) ; première image lente (modèle à froid) ; la création et la rotation de clés d'API se font par l'API.
- **Non rejoués** : 150 scores ; promotion/rollback de modèle par l'interface ; importation Data Studio.
- **Traces de test** : 2 conversations QA dans l'assistant (« QA finale… ») et un compte désactivé ; aucune donnée opérationnelle modifiée.
- Requête `wait_for_function` bloquée par la CSP du portail : la CSP est donc bien active (comportement voulu).

## Commandes
Depuis la racine du dépôt (`python` = `.venv-vq360`) :
- Démarrer / vérifier : `python services/visionquality-frontend/deploy/l15c_stack.py up <projet>` puis `... check`.
- Arrêter : `python services/visionquality-frontend/deploy/l15c_stack.py down` (garder les volumes).
- **Rollback exact** : `L15C_PORTAL_TAG=net19 L15C_ASSISTANT_TAG=net16 python services/visionquality-frontend/deploy/l15c_stack.py up ms06 portal`. Les images `net19`, `net16` et `pre-final-20270101` sont conservées.
- Revenir au nouveau état : même commande sans les deux variables.

## Scénario de démonstration (environ 12 minutes)
1. **Vue d'ensemble** (1 min) : 8 indicateurs, filtres, bandeau de provenance ouvert.
2. **Catalogue** (1 min) : produits métier séparés des fixtures, capacités réelles, Screw en diagnostic.
3. **Inspection image** (2 min) : une image Bouteille avec défaut ; score, seuil, carte de chaleur ; insister sur « anomalie possible, jamais conforme ».
4. **Inspection en direct** (2 min) : pack de simulation, bandeau SIMULATION, pistes, 0 image abandonnée.
5. **Historique et Active Learning** (1 min) : revue humaine, traçabilité.
6. **Quality Intelligence et Qualité prédictive** (2 min) : alertes avec cause, NO-GO expliqué avec conditions.
7. **Data Studio et ML Studio** (1 min) : DVC, comparatif PatchCore/PaDiM/baseline.
8. **Assistant IA** (1 min) : poser Q2 ; ouvrir « Preuves techniques » pour les SHA-256.
9. **Administration** (1 min) : matrice RBAC, clés d'API listées sans secret.
Préparer avant : fermer Chrome et les autres applications (RAM), poser une première question à l'assistant 2 minutes avant pour charger le modèle.

Captures : `docs/refactoring/final/` (11 modules, 6 réponses de l'assistant, 3 scénarios).
