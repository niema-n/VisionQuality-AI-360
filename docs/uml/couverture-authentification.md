# Couverture d'authentification des routes (généré)

Fichier généré par `python tools/docs/auth_coverage.py write` à partir des décorateurs FastAPI des sept services ; ne pas modifier à la main.
`check` échoue si une route n'a pas de garde reconnue ou si ce fichier n'est plus à jour.

**89 routes gardées, 12 sondes de santé sans authentification.** `/metrics` n'est pas une route applicative : il est servi par le composant d'observabilité partagé, derrière un jeton de scrape.

**Clés d'API :** seule MS07 les accepte (`POST /auth/api-key-tokens`), pour une identité technique de type service, et les échange contre un JWT court à audience unique et portées bornées (intersection de la clé et du compte, jamais plus large). MS01 à MS06 ne valident que des JWT : aucune route n'accepte une clé d'API directement. Les identités d'introspection sont exclues des clés d'API.

Porteur « utilisateur ou service » : la garde vérifie la signature, l'émetteur, l'audience, l'expiration et la permission, mais pas le type de porteur. « utilisateur » : un jeton de service est refusé. « service » : un jeton d'utilisateur est refusé.

## MS01

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| GET | `/v1/active-learning/candidates` | utilisateur | `inspections:review` |  |
| GET | `/v1/analytics/records` | service | `inspections:analytics` |  |
| GET | `/v1/analytics/video-events` | service | `inspections:analytics` |  |
| GET | `/v1/annotation-exports` | utilisateur | `inspections:export` |  |
| GET | `/v1/inspections` | utilisateur | `inspections:read` |  |
| POST | `/v1/inspections` | utilisateur | `inspections:create` |  |
| GET | `/v1/inspections/{inspection_id}` | utilisateur | `inspections:read` |  |
| GET | `/v1/inspections/{inspection_id}/heatmap` | utilisateur | `inspections:read` |  |
| GET | `/v1/inspections/{inspection_id}/image` | utilisateur | `inspections:read` |  |
| POST | `/v1/inspections/{inspection_id}/reviews` | utilisateur | `inspections:review` |  |
| GET | `/v1/video-sessions` | utilisateur | `inspections:read` |  |
| POST | `/v1/video-sessions` | utilisateur | `inspections:create` |  |
| POST | `/v1/video-sessions/recover` | utilisateur | `inspections:create` |  |
| GET | `/v1/video-sessions/recoverable` | utilisateur | `inspections:create` |  |
| GET | `/v1/video-sessions/{session_id}` | utilisateur | `inspections:read` |  |

## MS02

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| POST | `/v1/detections` | utilisateur ou service | `inspections:create` |  |
| WEBSOCKET | `/v1/live` | utilisateur | `inspections:create` | jeton vérifié dans la session, revalidé périodiquement |
| WEBSOCKET | `/v1/live/tracking` | utilisateur | `inspections:create` | jeton vérifié dans la session, revalidé périodiquement |
| GET | `/v1/models` | utilisateur ou service | `inspections:read` |  |
| POST | `/v1/products/{product}/analyses` | utilisateur ou service | `inspections:create` |  |
| POST | `/v1/recognitions` | utilisateur ou service | `inspections:create` |  |
| POST | `/v1/routings` | utilisateur ou service | `inspections:create` |  |
| GET | `/v1/video-sessions` | service | `inspections:create` |  |
| GET | `/v1/video-sessions/{session_id}` | service | `inspections:create` |  |

## MS03

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/catalogue` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/catalogue/{dataset_id}/versions` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/catalogue/{dataset_id}/versions/{version}/publications` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| POST | `/catalogue/{dataset_id}/versions/{version}/publications` | utilisateur | `datasets:write` | HTTPS obligatoire, session active vérifiée auprès de MS07 à chaque appel |
| GET | `/datasets` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/datasets/{dataset_id}/profile` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/datasets/{dataset_id}/quality` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| GET | `/info` | utilisateur ou service | `datasets:read` | garde commune du routeur |
| GET | `/operations/{operation_id}` | utilisateur ou service | `datasets:read` | garde commune du routeur |

## MS04

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| GET | `/v1/deployments/{environment}/{product}` | utilisateur ou service | `models:read` |  |
| POST | `/v1/deployments/{environment}/{product}` | utilisateur | `models:deploy` |  |
| POST | `/v1/deployments/{environment}/{product}/rollbacks` | utilisateur | `models:deploy` |  |
| GET | `/v1/models` | utilisateur ou service | `models:read` |  |
| GET | `/v1/models/{model_id}` | utilisateur ou service | `models:read` |  |
| POST | `/v1/models/{model_id}/approvals` | utilisateur | `models:publish` |  |
| GET | `/v1/models/{model_id}/events` | utilisateur ou service | `models:read` |  |
| POST | `/v1/models/{model_id}/retirements` | utilisateur | `models:publish` |  |
| GET | `/v1/models/{model_id}/weights` | utilisateur ou service | `models:read` |  |
| GET | `/v1/products` | utilisateur ou service | `models:read` |  |
| POST | `/v1/products` | utilisateur | `models:deploy` |  |
| GET | `/v1/resolution/{environment}/{product}` | utilisateur ou service | `models:read` |  |

## MS05

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| GET | `/v1/alerts` | utilisateur | `quality:read` |  |
| POST | `/v1/alerts/{alert_id}/acknowledgements` | utilisateur | `quality:manage` |  |
| GET | `/v1/baselines` | utilisateur | `quality:read` |  |
| POST | `/v1/baselines` | utilisateur | `quality:manage` |  |
| GET | `/v1/forecasts` | utilisateur | `quality:read` |  |
| GET | `/v1/kpis` | utilisateur | `quality:read` |  |
| GET | `/v1/predictive/experiment` | utilisateur | `quality:read` |  |
| GET | `/v1/predictive/reference` | utilisateur | `quality:read` |  |
| GET | `/v1/runs` | utilisateur | `quality:read` |  |
| POST | `/v1/runs` | utilisateur | `quality:manage` |  |
| GET | `/v1/runs/{run_id}` | utilisateur | `quality:read` |  |
| GET | `/v1/sources/status` | utilisateur | `quality:read` |  |
| GET | `/v1/video-events/summary` | utilisateur | `quality:read` |  |

## MS06

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/health/live` | aucun | `sonde de santé` | sans authentification |
| GET | `/health/ready` | aucun | `sonde de santé` | sans authentification |
| GET | `/v1/conversations` | utilisateur | `diagnostics:read` |  |
| POST | `/v1/conversations` | utilisateur | `diagnostics:create` |  |
| DELETE | `/v1/conversations/{conversation_id}` | utilisateur | `diagnostics:create` |  |
| GET | `/v1/conversations/{conversation_id}` | utilisateur | `diagnostics:read` |  |
| POST | `/v1/conversations/{conversation_id}/turns` | utilisateur | `diagnostics:create` |  |
| DELETE | `/v1/conversations/{conversation_id}/turns/current` | utilisateur | `diagnostics:create` |  |

## MS07

| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |
|---|---|---|---|---|
| GET | `/api-keys` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/api-keys` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| DELETE | `/api-keys/{key_id}` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/api-keys/{key_id}/rotation` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/auth/api-key-tokens` | identifiants dans le corps | `échange contre un JWT` | limitation de débit, sans jeton préalable |
| POST | `/auth/login` | identifiants dans le corps | `échange contre un JWT` | limitation de débit, sans jeton préalable |
| POST | `/auth/logout` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| PUT | `/auth/password` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| GET | `/auth/profile` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/auth/refresh` | identifiants dans le corps | `échange contre un JWT` | limitation de débit, sans jeton préalable |
| POST | `/auth/service-tokens` | identifiants dans le corps | `échange contre un JWT` | limitation de débit, sans jeton préalable |
| POST | `/inspection-introspection` | service | `audience d'introspection dédiée` | TLS obligatoire, identité technique dédiée |
| POST | `/introspection` | service | `audience d'introspection dédiée` | TLS obligatoire, identité technique dédiée |
| POST | `/model-introspection` | service | `audience d'introspection dédiée` | TLS obligatoire, identité technique dédiée |
| POST | `/quality-introspection` | service | `audience d'introspection dédiée` | TLS obligatoire, identité technique dédiée |
| GET | `/roles` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| GET | `/security-events` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/service-tokens` | identifiants dans le corps | `échange contre un JWT` | limitation de débit, sans jeton préalable |
| GET | `/sessions` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| DELETE | `/sessions/{session_id}` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| GET | `/users` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| POST | `/users` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| PUT | `/users/{user_id}/disabled` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| PUT | `/users/{user_id}/enabled` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
| PUT | `/users/{user_id}/role` | utilisateur ou service | `JWT d'audience auth` | permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire |
