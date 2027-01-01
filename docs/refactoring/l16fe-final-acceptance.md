# L16.F.E — Recette fonctionnelle et clôture (2026-12-31)

Base : `1b1c98dc`, pile principale `net15` → **`net16`** (MS02, MS06, portail). Verdicts : GO, GO sous réserve, NO-GO, NON TESTÉ.
Les preuves sont dans `evidence/l16fe/` (ignoré par Git) ; les journaux de qualification isolée sont dans `evidence/l16fe/verify/`.

## Méthode

- Pile isolée `vq360q16` (images `:net16`, alias `:q16`), démarrée avec l'exception RAM de 5 Gio (surveillance toutes les 2 s, suspension sous 3 Gio, arrêt sous 2 Gio). Minimum observé : environ 3,3 Go libres, aucune suspension. Plancher de 8 Gio rétabli.
- Chrome piloté par Playwright. Pile isolée : épingle SPKI de sa passerelle (CA non approuvée). Pile principale : TLS strict, sans aucune option de contournement.
- Les opérations qui modifient des données ont été faites dans la pile isolée uniquement. La pile principale n'a reçu que les tests en lecture et la qualification des scores.
- Résultats scientifiques et erreurs fonctionnelles sont séparés. Les annotations de référence YOLO sont issues d'une revue assistée par IA (exploratoire).

## Tâches

| Tâche | Verdict | Résumé |
|---|---|---|
| T1 Portail (BusyBox) | **GO** | Trivy 9 HIGH → 0 HIGH (1 MEDIUM). 6 rôles × pages : 0 erreur console, 0 débordement. Déployé en `net16` avec sauvegarde et rollback réel. |
| T2 MS02/MS06 sans pip | **GO sous réserve** | Aucune régression. HIGH 25 → 20, corrigeables 5 → 0, CRITICAL 2 inchangés (sans correctif Debian). |
| T3 WebSocket | **GO partiel** | Cause non démontrée, mesures ci-dessous. Aucun timeout modifié. |
| T4 Recette des modèles | **GO sous réserve** | Fonctionnel conforme ; limites scientifiques documentées. |
| T5 Frontend (11 pages) | **GO sous réserve** | Parcours de 13 étapes, 11 pages × tablette et mobile sans débordement. Importation de Data Studio et export non rejoués. |
| T6 Assistant | **GO** | Qwen3-VL réel, 5/5, Tool Calling, sources, isolation (net16 isolé et principale). |
| T7 Data Engineering et MLOps | **GO sous réserve** | Preuves L16.5/L16.5B réutilisées. Promotion et rollback par l'interface : NON TESTÉ (voir plus bas). |
| T8 Quality Intelligence | **GO** | Voir tableau. NO-GO scientifiques conservés. |
| T9 Sécurité, observabilité | **GO** | Entrées invalides et récupération testées ; le reste réutilisé. |
| T10 Corrections | **GO** | 3 défauts corrigés, tests rejoués. |
| T11 Qualification finale | **GO** | Voir plus bas. |
| T12 Clôture | **GO** | Ce rapport, matrice mise à jour. |

## T1/T2 — Sécurité et déploiement

- Sauvegarde : `<dossier-sauvegardes>/pre-l16fe-20261231` (volumes `ms02_spool` et `ms06_history`, SHA-256 vérifiés, archives relues). Étiquettes `:pre-l16fe-20261231` posées sur les images `net15`.
- Déploiement : `l15c_stack.py up` avec `FINISH_TAG` = `net16` par défaut ; `L15C_FINISH_TAG=net15` est le rollback exact. Aucun volume ni secret touché.
- Rollback réel vers `net15` : images `net15` en place, 150 scores identiques (écart 0), puis restauration de `net16` : 24 conteneurs sains, 150 scores identiques, `check` OK.
- Les images runtime n'ont plus `pip` (`python -m pip` : « No module named pip »). OpenVINO 2025.4.1, torch 2.15.0+cpu, anomalib et pypdf 7.4.2 importés ; 7 services 5/5 et assistant 5/5 sur la pile principale `net16`.
- CVE restantes de MS02/MS06 : paquets Debian sans correctif (libsqlite3-0 CVE-2025-7458, zlib1g CVE-2023-45853 en CRITICAL). Exposition limitée : services non exposés directement, derrière la passerelle TLS, utilisateur non-root. À rejouer à la prochaine mise à jour de l'image de base.

## T3 — WebSocket (30 min)

Reproduit dans la pile isolée avec 3 poignées de main simultanées (sans trames, uniquement jeton « ready ») :

| Variante | Poignées de main | Échecs |
|---|---|---|
| Contexte TLS partagé | 240 | 5 (≈ 2,1 %) |
| Contexte TLS propre à chaque fil | 240 | ≥ 5 |
| Départs décalés de 150 ms | 180 | 7 (≈ 3,9 %) |
| HTTPS simple (GET), 3 en parallèle | 600 | **0** |

- Signature constante : le client reçoit « no valid HTTP response » après 8,0 s, soit la valeur de `client_header_timeout 8s` de nginx.
- La cause est donc dans le chemin WebSocket, pas dans le TLS en général, ni dans le contexte TLS du client, ni dans la simultanéité stricte. Une seule poignée de main à la fois : 0/60 (mesure L16.F.D).
- Le fichier `nginx.conf` de la passerelle est monté en lecture seule : le journal `info` temporaire n'a pas pu être activé sans modifier l'image. La configuration principale n'a pas été touchée. Aucune capture réseau.
- Pistes non vérifiées : `proxy_pass` avec variable et résolveur, un seul `worker_processes`. **Aucun correctif** (cause non démontrée), timeouts et sécurité inchangés. Impact : la connexion échoue proprement après 8 s ; le portail peut réessayer.

## T4 — Recette des modèles (Chrome, pile isolée)

| Cas | Attendu | Observé | Verdict |
|---|---|---|---|
| Bottle, défauts (3) | signalés | 3/3 | GO |
| Bottle, normales (3) | non signalées | 2/3 (1 faux positif : score 1,754 pour un seuil 1,7146) | GO sous réserve (scientifique) |
| Metal Nut, défauts (4) / normales (3) | signalés / non signalées | 4/4 et 3/3 | GO |
| Screw | jamais déclaré conforme | « Révision humaine obligatoire », NO-GO affiché, scores 1,83 à 2,13 pour un seuil 2,0423 | GO (restriction préservée) |
| Variantes flou, sombre, clair de bonnes images | à observer | 6/6 signalées : sensibilité à l'éclairage et au flou | Limite scientifique, pas une erreur fonctionnelle |
| Score, seuil, durée, carte de chaleur et masque | affichés | présents | GO |
| Reconnaissance automatique du produit | « Indisponible » par conception | inconnu pour toutes les images ; bruit et dégradé → « Produit inconnu » | GO |
| YOLO, 12 images à une classe | comptes exacts | 12/12 | GO |
| YOLO, 3 images à objets multiples | comptes de référence | écarts (Screw 17 pour 14 ; Screw 12 pour 14, Nut 1 à 2) | GO sous réserve (scientifique, annotations assistées par IA) |
| YOLO, flou, sombre, clair de Bolt | Bolt | correct | GO |
| YOLO, bruit | aucune détection | aucune | GO |
| Simulation de suivi | bandeau « simulation », FPS, pistes | présents, 7 à 8,6 FPS ; images abandonnées sous charge (contre-pression) ; les passages en boucle recomptent les pistes | GO sous réserve |
| Vidéo locale (webm tirée d'images autorisées) | détection | « Nut » détecté, 0 erreur console | GO |

Aucune pièce détectée n'est présentée comme conforme. Le suivi par la simulation ne vaut pas une qualification physique.

## T5 — Frontend

| Fonction | Résultat | Preuve | Verdict |
|---|---|---|---|
| Parcours de 13 étapes (connexion, tableau de bord, catalogue et création de produit, Data Studio, ML Studio, image inconnue, carte de chaleur et masque, historique, Active Learning, qualité simulée, vidéo WebSocket, assistant avec citations, administration, mobile) | réussi | `verify/` et `screens-journey/` | GO |
| 11 pages × tablette (820 px) et mobile (390 px) | 0 débordement horizontal, navigation par tiroir fonctionnelle | `responsive.json` | GO |
| 6 rôles sur la pile principale, TLS strict | 11 / 6 / 8 / 7 / 3 / 3 pages, 0 erreur, 0 débordement, source opérationnelle par défaut | `screens-main/` | GO |
| Importation Data Studio, téléchargement d'export, filtres de l'historique vidéo | non rejoués dans cette phase (couverts en tests L16.F.B et en pile isolée L16.5) | | NON TESTÉ ici |

## T6 à T9 — Services

| Fonction | Résultat | Verdict |
|---|---|---|
| Assistant : questions, citations, outils MS01/MS04, refus, isolation | 5/5 sur net16 isolé et sur la pile principale | GO |
| PDF concurrents | un seul tour à la fois par conception, aucun mélange (L16.F.D) | GO |
| Data Engineering : Bronze/Silver/Gold, Pandera, DVC, RBAC, lignage | preuves L16.5/L16.5B réutilisées | GO (preuve existante) |
| Registre MS04, versions, hachages, rollback autorisé (API) | 7 services PASS, dont le rollback autorisé et le refus d'un rôle lecteur | GO |
| Promotion et rollback par l'interface sur un produit de qualification | pré-requis (produit QA enregistré par un entraînement) absent de la pile isolée ; aucun entraînement lancé | NON TESTÉ |
| Prévision (qualité prédictive) | 30/30 | GO |
| Chemin B2 éligible | 25 PASS après amorçage des faits de qualification | GO |
| Révision humaine → étiquette → évaluation MS05, rejeu idempotent | 20 inspections, 17 revues, 3 rejeux refusés (409), 2 exécutions acceptées | GO |
| Entrées invalides (aucun jeton, jeton falsifié, non-image, vide, mauvais type, 40 Mo, produit inconnu, traversée de chemin) | 401, 401, 422, 422, 415, 413, 404, 404 ; aucun 5xx ; requête valide ensuite : 200 | GO |
| Clés d'API, TLS, Prometheus, Grafana, Alertmanager, JWT | preuves DEP.3A.2, L16.1B et DEP.3C.C ; 11/11 cibles Prometheus vérifiées en fin de phase | GO (preuve existante) |

## T10 — Corrections

1. Catalogue : le produit qui vient d'être créé reste visible (section de qualification ouverte automatiquement).
2. Libellés français des clés de prévision (`training_through`, `horizon`, `method`, `strategy`, `n_folds`, `folds`, `rolling_origin`, `next_observed_day`).
3. Nombres décimaux de l'arbre de données en notation française (arrondis à 4 décimales).

Tests du portail : 48/48 dans Node 22 ; construction Docker réussie ; `ruff` sans erreur sur le harnais modifié.

## Incident de procédure (corrigé)

`seed_predictive_qualification.py` visait un volume codé en dur (`vq360-net4-ms05_quality`, ancienne pile net4 inutilisée). Ce volume contenait déjà des faits QA d'une qualification antérieure (1 030 lignes), que mon amorçage a remplacés puis que `--remove` a supprimés (**correction de L16.F.F : ce texte disait « insérées »**). Le scénario a été amorcé sur le volume `vq360q16-ms05_quality`. Le script est corrigé en L16.F.F (volume explicite et isolé obligatoire). Par ailleurs, l'image `alpine:3` (8 Mo) a été téléchargée pour archiver les volumes.

## T11 — Qualification finale (pile principale `net16`)

| Contrôle | Résultat |
|---|---|
| Conteneurs | 24 sains (dont `obs-alert-sink`, désormais avec healthcheck) |
| `l15c_stack.py check` | OK |
| 150 scores | identiques (écart maximal 0, 150/150 décisions) après déploiement, après rollback et après restauration |
| 35 fichiers gelés | identiques (empreinte d'arbre `f60b9836…`) |
| Cibles Prometheus | 11/11 |
| Chrome, TLS strict, 6 rôles | 0 erreur |
| 7 microservices | PASS |
| Assistant (Qwen3-VL) | 5/5 |

Autres projets, volumes, modèles, jeux de données et sauvegardes : non touchés. Aucun entraînement, seuil inchangé, aucune promotion, aucun push.

## Réserves restantes

- Cause de la poignée de main WebSocket lente (reproductible, 2 à 4 %) non démontrée ; enquête à poursuivre avec une passerelle de qualification dont `error_log` est modifiable.
- CVE CRITICAL sans correctif Debian dans MS02/MS06.
- Promotion et rollback par l'interface, importation Data Studio et export non rejoués.
- Détection d'objets multiples : écarts de comptage ; annotations de référence assistées par IA.
- Les volumes `vq360q16-*`, le réseau `vq360q16-services` et les étiquettes `:q16` de la pile isolée sont **conservés** en attente d'autorisation explicite de suppression.
