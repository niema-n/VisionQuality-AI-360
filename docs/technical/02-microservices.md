# 2. Les sept microservices

Chaque service possède son API FastAPI (Python), ses tests, son `pyproject.toml` et son `uv.lock`, son Dockerfile et son contrat d'authentification. Les routes ci-dessous sont extraites du code source ; toutes exigent un JWT à l'audience du service, sauf `/health/live` et `/health/ready`. Les contrats OpenAPI sont servis par `/openapi.json` de chaque service. Détails opérationnels : le `README.md` de chaque dossier `services/ms0x-*`.

## MS01 — Inspection (`services/ms01-inspection`) — opérationnel (QA locale)

- **Responsabilités :** enregistrer les inspections d'image (appel de MS02 avec une identité de service, validation du résultat par MS04), tenir l'historique, la revue humaine (verdict définitif), l'export d'annotations, les candidats d'apprentissage actif, la persistance des sessions vidéo et de leurs événements.
- **Technologies :** FastAPI, SQLite WAL, passerelle nginx propre.
- **Routes :** `GET/POST /v1/inspections`, `GET /v1/inspections/{id}` (+ `/image`, `/heatmap`), `POST /v1/inspections/{id}/reviews`, `GET /v1/annotation-exports`, `GET /v1/active-learning/candidates`, `GET /v1/analytics/records`, `GET /v1/analytics/video-events`, `GET/POST /v1/video-sessions` (+ `/recoverable`, `/recover`, `/{session_id}`).
- **Entrées/sorties :** image PNG ; enregistrement avec identité et version du modèle du registre, score brut, décision, chemin de la preuve visuelle.
- **Dépendances :** MS07 (jetons, introspection), MS02 (inférence), MS04 (résolution).
- **Sécurité :** permissions `inspections:create` / `inspections:read` ; un opérateur ne voit que ses sessions vidéo, un relecteur voit tout ; Screw répond toujours `human_review_required`.

## MS02 — Computer Vision (`services/ms02-computer-vision`) — Bottle et Metal Nut expérimentaux, Screw diagnostic, détecteur expérimental

- **Responsabilités :** inférence CPU PatchCore dont les poids sont vérifiés par SHA-256 et résolus via MS04 ; détecteur de pièces YOLO26n exécuté par OpenVINO (sans importer Ultralytics) ; reconnaissance expérimentale par prototypes de couleur, avec abstention ; routage avec abstention ; flux WebSocket avec suivi multi-objets.
- **Technologies :** FastAPI, Anomalib 2.9.0 (bibliothèque externe figée), PyTorch CPU, OpenVINO, NumPy.
- **Routes :** `GET /v1/models`, `POST /v1/products/{product}/analyses` (PNG), `POST /v1/detections`, `POST /v1/recognitions`, `POST /v1/routings`, `GET /v1/video-sessions` (+ `/{id}`), WebSocket `/v1/live` et `/v1/live/tracking`.
- **Limites :** 2 analyses simultanées (sinon `503 analysis_capacity_reached`), 3 flux simultanés (configurable) ; MS02 refuse de démarrer si les poids du détecteur ne correspondent pas à leur SHA-256.
- **Sécurité :** JWT sans état sur toutes les routes ; les flux exigent un jeton neuf renouvelé à intervalles bornés (chapitre 6) ; aucun modèle non qualifié ne déclare une pièce conforme.

## MS03 — Data Engineering (`services/ms03-data-engineering`) — opérationnel (QA locale)

- **Responsabilités :** audit et qualification de jeux de données, pipeline Bronze → Pandera → Silver → Gold, partitions scientifiques sans fuite, publication versionnée, catalogue et lignage, registre DVC (chapitre 3).
- **Technologies :** FastAPI, PostgreSQL 17, MinIO, Pandera, DVC, Parquet.
- **Routes :** `GET /api/v1/info`, `/datasets`, `/datasets/{id}/profile`, `/datasets/{id}/quality`, `/catalogue`, `/catalogue/{id}/versions`, `/catalogue/{id}/versions/{v}/publications`, `/operations/{id}` ; `POST /api/v1/catalogue/{id}/versions/{v}/publications`.
- **Persistance :** 9 tables PostgreSQL ; objets dans MinIO. Le catalogue de la pile principale contient le jeu synthétique `synthetic-disc` (CC0, sans valeur scientifique).
- **Sécurité :** la publication est réservée aux rôles `data_engineer` et `admin` ; elle passe par un service HTTPS optionnel (`ms03-publisher`) avec vérification de certificat.

## MS04 — ML Lifecycle (`services/ms04-ml-lifecycle`) — opérationnel (QA locale)

- **Responsabilités :** suivi des expériences (MLflow 3.18.1, Tracking et Model Registry), registre gouverné (approbation, retrait, sélection, retour arrière), résolution des modèles pour MS02 (chapitre 5).
- **Routes (registre) :** `GET /v1/products`, `GET /v1/models` (+ `/{id}`, `/{id}/events`, `/{id}/weights`), `POST /v1/models/{id}/approvals`, `POST /v1/models/{id}/retirements`, `GET/POST /v1/deployments/{environnement}/{produit}`, `POST …/rollbacks`, `GET /v1/resolution/{environnement}/{produit}`, `POST /v1/products`.
- **Sécurité :** permissions `models:read`, `models:publish`, `models:deploy` ; approbation et déploiement réservés à des humains distincts.

## MS05 — Quality Intelligence (`services/ms05-quality-intelligence`) — opérationnel (QA locale) ; module prédictif expérimental

- **Responsabilités :** KPI industriels, dérive statistique (Evidently), accord prédictif avec les verdicts humains définitifs, alertes persistantes sans action automatique (`automatic_action: "none"`), résumé des événements vidéo, module de qualité prédictive expérimental.
- **Routes :** `GET /v1/kpis`, `/alerts` (+ `POST /alerts/{id}/acknowledgements`), `/baselines` (+ `POST`), `/runs` (+ `POST`, `/{id}`), `/forecasts`, `/sources/status`, `/video-events/summary`, `/predictive/experiment`, `/predictive/reference`.
- **Entrées :** faits anonymes de MS01 (aucune image, aucune identité d'opérateur). **Orchestration :** Prefect.
- **Sécurité :** ne réentraîne, ne promeut, ne déploie et n'annule jamais un modèle.

## MS06 — Assistant (`services/ms06-assistant`) — expérimental

- **Responsabilités :** assistant multimodal local, conversations privées, consultation de MS01 et MS04 par Tool Calling (chapitre 6).
- **Routes :** `GET/POST /v1/conversations`, `GET/DELETE /v1/conversations/{id}`, `POST /v1/conversations/{id}/turns`, `DELETE …/turns/current`.
- **Technologies :** FastAPI, SQLite, Ollama (`qwen3-vl:2b-instruct`, digest épinglé, Apache-2.0).
- **Sécurité :** isolation des données et des sessions par utilisateur ; faits métier cités avec endpoint, date et SHA-256 du JSON ; observations du modèle présentées comme hypothèses.

## MS07 — Authentication (`services/ms07-authentication`) — opérationnel (QA locale)

- **Responsabilités :** comptes, connexion, rafraîchissement, déconnexion, rôles, sessions révocables, identités techniques de service, clés API pour identités techniques, journal d'événements de sécurité, JWKS.
- **Routes publiques :** `POST /v1/auth/login|refresh|logout`, `PUT /v1/auth/password`, `GET /v1/auth/profile`, `GET /.well-known/jwks.json`. **Administration :** `GET/POST /v1/users`, `PUT /v1/users/{id}/role|enabled|disabled`, `GET /v1/roles`, `GET/DELETE /v1/sessions`, `GET /v1/security-events`, `GET/POST/DELETE /v1/api-keys` (+ `/rotation`). **Jetons techniques :** `POST /v1/auth/service-tokens`, `POST /v1/auth/api-key-tokens`. **Interne :** `POST /v1/internal/*introspection`, `/v1/internal/service-tokens`.
- **Technologies :** FastAPI, PostgreSQL, Alembic, JWT RS256. Jeton d'accès : 300 s au plus ; jeton de rafraîchissement : 7 jours par défaut.
- **Persistance :** PostgreSQL (`ms07`), migrations 0001 à 0005.

## Composants transverses

| Composant | Rôle |
|---|---|
| `packages/vq360-jwt-contract` | validation JWT commune (signature, émetteur, audience, JWKS avec rafraîchissement) |
| `services/visionquality-frontend` | portail React/TypeScript, passerelle, atelier Studio, lanceurs de pile |
| `deploy/vq360.py` | lanceur portable (profils `demo` et `full`), secrets, TLS, artefacts vérifiés |
| `docker/net4/net4.py` | construction et pile isolée à partir des fichiers suivis |
