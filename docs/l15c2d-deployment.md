# L15C.2D — déploiement expérimental du détecteur (MS02 + portail)

**Statut:** déployé dans la pile principale, **exploratoire, non promu, non qualifié**. Aucun entraînement, NNCF non installé, aucun push.
Une pièce **détectée** n'est **jamais** une pièce **conforme**: le détecteur dit « un objet de cette classe est probablement ici », rien sur la qualité ni les défauts. Le portail l'écrit à chaque affichage.
Les validations CVAT (tâche 134, tâches Bolt/Screw) et la collecte webcam restent **en attente**.

## T1 — Licences (rien n'est validé juridiquement)
| Élément | Licence | Source de la vérification |
|---|---|---|
| Code Ultralytics 8.4.250 | AGPL-3.0 | métadonnées de la roue, `docs/l15c-yolo-license.md` |
| Poids YOLO26 préentraînés (`yolo26n.pt`) | AGPL-3.0 (déclarée par Ultralytics) | `docs/l15c-yolo-license.md` |
| Poids affinés `best.pt` et export OpenVINO | AGPL-3.0: `metadata.yaml` de l'export porte « AGPL-3.0 License » ; modèles entraînés avec le code Ultralytics = œuvre dérivée selon l'éditeur | `evidence/ms02-l15c2d/detector/metadata.yaml` |
| Données d'entraînement | Mendeley CC BY 4.0; Roboflow Mechanical Fasteners CC BY 4.0 (déclarée par le déposant); MVTec Screws CC BY-NC-SA 4.0 (ShareAlike) | `docs/l15c1-resume-decisions.md` |
| Runtime OpenVINO (dans l'image MS02) | Apache-2.0 | paquet `openvino` |

**Choix de conception:** le service MS02 n'importe pas Ultralytics (AGPL); il décode la sortie du graphe avec NumPy et le runtime OpenVINO. Cela réduit le couplage de code, **pas** la nature dérivée des poids: l'éditeur considère que ses poids et ceux entraînés avec son code relèvent de l'AGPL, et la clause réseau de l'AGPL joue dès que d'autres personnes interagissent avec le service. Conclusion pratique: **déploiement local, usage académique non commercial, poids hors Git** (dossier `evidence/ms02-l15c2d/detector/`, ignoré, avec `manifest.json` et SHA-256). Toute distribution des poids ou du service à un tiers reste soumise à une décision de licence (AGPL assumée avec publication du code, licence Enterprise, ou autre détecteur) et à la réponse de MVTec (demande non envoyée). Votre accord ne remplace pas l'autorisation des titulaires de droits.

## T2 — Déploiement avec retour arrière
- **Artefact:** `evidence/ms02-l15c2d/detector/` (best.xml, best.bin, metadata.yaml, manifest.json). `best.bin` SHA-256 `84726bc94bb609420231ad1e3790dd7e394485bf7d3e222d5e444c2a4f1ff9ce`.
- **Images:** `vq360-ms02:net8` (code du détecteur) et `vq360-frontend:net8` (panneau de détection); **les `:net7` sont conservées** (IDs avant déploiement dans `docs/refactoring/l15c2d/before-deploy.txt`). Les autres 17 conteneurs n'ont pas été touchés.
- **MS02:** `MS02_DETECTOR_DIR=/detector` (montage en lecture seule) et `MS02_DETECTOR_SHA256`; **MS02 refuse de démarrer si les poids ne correspondent pas** (vérifié dans un conteneur jetable avec un mauvais SHA: « refusing to serve them »). Sans `MS02_DETECTOR_DIR`, la route n'existe pas.
- **Passerelle:** `services/ms01-inspection/gateway/nginx.conf` autorise `/ms02/v1/detections` (liste blanche existante); `nginx -t` puis rechargement des deux passerelles, sans les redémarrer.
- **Déclaration:** `l15c_stack.py` (variable `L15C_DETECTOR`, défaut actif) ajoute `compose.ms02-detector-l15c.yaml` et les tags `net8` de `ms02/api` et `portal/frontend` seulement. `l15c_stack.py check` est OK (plus de DRIFT).
- **Commandes:**
  - construire (les `:net7` ne sont pas écrasées): `docker build -t vq360-ms02:net8 --build-arg CPU_IMAGE=vq360-ms02-base:cpu --build-context jwt-contract=packages/vq360-jwt-contract services/ms02-computer-vision` et `docker build -t vq360-frontend:net8 services/visionquality-frontend`;
  - déployer: `python docker/migration/main_stack.py up ms02 portal`;
  - **retour arrière:** `L15C_DETECTOR=off python docker/migration/main_stack.py up ms02 portal` (PowerShell: `$env:L15C_DETECTOR='off'; python ...; Remove-Item Env:L15C_DETECTOR`).
- **Retour arrière exécuté pour de vrai:** images revenues aux IDs d'origine, pas de variables `MS02_DETECTOR_*`, `/v1/detections` → 404, `/v1/models` → 200 (`rollback-check.txt`); puis redéploiement en `net8`, retests passés.
- Les deux conteneurs gardent `restart: unless-stopped` et leurs volumes/réseaux.

## T3 — Portail
Page « Inspection en direct », panneau « Détection des pièces » (`src/detection.ts`, `src/inspection.tsx`): bouton « Détecter les pièces (expérimental) » (image courante de la webcam, d'une vidéo ou de la simulation), boîtes superposées avec classe (Boulon, Écrou, Vis, Rondelle) et confiance en %, compteur par classe, latence MS02 et aller-retour, SHA-256 des poids, badges **EXPÉRIMENTAL** et, en simulation, **SIMULATION**, avec l'avis « n'est pas une pièce conforme ». La réponse est validée strictement côté navigateur (statut `exploratory_not_promoted`, `promoted: false`, classes connues, confiances dans [0, 1]); toute autre forme est refusée. Les boîtes sont bornées à l'image et calées sur le rectangle réellement dessiné de la vidéo (letterbox). Arrêter la source efface les boîtes. Un compte en lecture seule ne voit même pas la page.
Tests: 8 tests Node (`tests/detection.test.ts`, `domain.test.ts`) passés dans `node:22-alpine`; `tsc --noEmit` et `vite build` passés (construction de l'image).

## T4 — Parcours complet (Chrome → passerelle → JWT → MS02)
`docker/migration/verify_detector.py` (via `qualify_main.py`, vrais jetons MS07, TLS vérifié avec le CA local) — 6 parcours sur 6:
- **Authentification et RBAC:** opérateur 200; sans jeton 401; jeton invalide 401; lecture seule 403.
- **Limites d'entrée:** non-PNG 422, mauvais type 415, confiance hors limites 422, 9 Mio 413, GET 405.
- **Concurrence:** 16 requêtes sur 8 fils: 2 × 200 et 14 × 503 `analysis_capacity_reached` (limite voulue de 2 analyses simultanées), **aucune erreur 500**. *Un premier essai a révélé un vrai défaut: 1 × 500 « Infer Request is busy » (une requête d'inférence OpenVINO partagée). Corrigé par un verrou; test de non-régression ajouté et vérifié (échoue sans verrou).*
- **Modèles d'anomalies:** catalogue inchangé (bottle, metal_nut: `experimental_candidate`; screw: `predictive_no_go`).
- **Révocation:** MS02 vérifie le JWT d'accès sans état (signature, audience, expiration) pour **toutes** ses routes. Après révocation de la session, le jeton reste accepté jusqu'à son expiration (TTL 300 s) — sur la route de détection **comme** sur `/v1/models`. C'est le comportement existant de MS02, non modifié: fenêtre résiduelle de révocation ≤ 300 s.
- **Chrome réel** (`tests/detection_browser.py`, mode simulation, 40 images): boîtes dessinées avec classe et confiance, bannières SIMULATION et EXPÉRIMENTAL visibles, aucune affirmation de conformité dans la page, boîtes à l'intérieur de l'image dessinée, boîtes effacées à l'arrêt; opérateur OK; lecture seule: page absente. Captures: `evidence/l15c2d/detection-operator.png` (images de jeux de données uniquement).
- **Balayage:** une détection par image simulée via le chemin du portail: 40 sur 40 avec la bonne classe en tête, **mais 29 de ces 40 images sont des copies exactes d'images d'ENTRAÎNEMENT, 6 de VALIDATION et 5 hors du bundle** (5 sur 5 corrects, n trop faible). Ce balayage valide la chaîne, **pas la précision**.

## T5 — Performances, sécurité, non-régression
- **Latence** (40 images PNG, séquentielles, via la passerelle, machine avec la pile complète active): aller-retour p50 83 ms, p95 121 ms, p99 140 ms; inférence MS02 médiane 70 ms; débit ≈ 12 images/s. Plusieurs mesures indépendantes ont donné 83 à 104 ms de p50 (machine variable): ce sont des ordres de grandeur, pas un benchmark au repos.
- **Ressources MS02** (quota 4 CPU / 4 Gio): mémoire 662 → 673 Mio pendant la charge; CPU jusqu'à 232 % pendant les rafales, 0,4 % au repos. RAM libre de l'hôte: 6,4 Go.
- **Sécurité:** même JWT/RBAC (`inspections:create`) que les analyses; PNG uniquement; limites de taille et de dimensions identiques; poids vérifiés par SHA-256 au démarrage (échec fermé); route absente par défaut; montage en lecture seule; conteneur inchangé (non-root, lecture seule, `cap_drop ALL`).
- **Non-régression:** 150 scores d'anomalies identiques (0 différence); 35 fichiers gelés identiques; 19/19 conteneurs sains; `l15c_stack.py check` OK; PatchCore, seuils, décisions et restriction Screw inchangés.
- Tests: MS02 (détecteur, `test_vision`, `test_registry_models`) passés dans l'image `:net7`; Ruff propre.

## Limites
- Aucun résultat de ce document ne qualifie le détecteur: mêmes sources pour entraînement et validation, arbitrage Bolt/Screw par IA, Washer à source unique, pas de webcam réelle.
- La latence d'une vidéo en direct dépend du navigateur et de la machine; 5 images/s ne sont pas garanties.
- Révocation: fenêtre ≤ 300 s (comportement existant de MS02).
- Le panneau analyse l'image courante à la demande; il n'y a pas de détection continue ni de suivi.
