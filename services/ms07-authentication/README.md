# MS07 · Authentication

MS07 v0.1.0 livre l’authentification et l’autorisation de VisionQuality AI 360 pour L01 / T2.2 bis. Le service possède son API FastAPI, sa base PostgreSQL, ses migrations Alembic et son verrou uv. L’architecture reprend les couches de MS03. `domain` contient les entités, `application` les cas d’usage et les ports, `infrastructure` les adaptateurs SQLAlchemy, Argon2id et RSA, et `api` les routes et schémas HTTP.

## Démarrage local

Depuis `services/ms07-authentication`, avec Docker Compose et uv.

```powershell
uv run --locked --no-dev python -m ms07_authentication.cli init-secrets
docker compose build api
docker compose up -d --wait --no-build
docker compose exec api ms07 bootstrap-admin root-admin
```

`init-secrets` génère les deux mots de passe PostgreSQL et une clé privée RSA 3072 dans `.secrets/`. Il réutilise les fichiers existants. Conserver ces fichiers avec le volume ou les sauvegarder séparément dans un coffre. Sous Linux, accorder par ACL l’accès en lecture à l’UID `999` pour les deux fichiers PostgreSQL, et à l’UID `10001` pour `db-password` et `signing-key.pem`. Les conteneurs utilisent les secrets Compose en lecture seule. Le compte PostgreSQL de MS07 possède sa base avec des privilèges de rôle ordinaires. Le service de migration exécute `upgrade head` avant le démarrage de l’API.

Le premier administrateur est créé une seule fois par la CLI avec saisie masquée et un mot de passe de 15 à 128 caractères. L’API permet ensuite à un administrateur de créer un compte avec le rôle `viewer`, puis de lui attribuer un rôle. Toute modification du rôle d’un compte exige un autre administrateur. Les mots de passe sont salés par Argon2id. Les seuils de connexion par défaut sont de 5 échecs par identifiant et de 50 par adresse du pair sur une fenêtre de 300 secondes. La réponse `429` fournit `Retry-After`. Le service utilise l’adresse du pair TCP. Derrière un proxy, plusieurs clients peuvent partager cette limite et la limitation par IP cliente doit être appliquée au proxy.

Depuis la racine du dépôt, la commande équivalente ouvre la saisie interactive dans le conteneur API.

```powershell
docker compose -f services/ms07-authentication/compose.yaml exec api ms07 bootstrap-admin root-admin
```

| Ressource | Adresse par défaut |
| --- | --- |
| API et Swagger | `http://127.0.0.1:8107/docs` |
| OpenAPI | `/openapi.json` · [contrat versionné](docs/openapi.json) |
| Liveness et readiness | `/health/live` et `/health/ready` |
| Clés publiques | `/.well-known/jwks.json` |

Le projet Compose `vq360-ms07` utilise un réseau interne pour PostgreSQL et le volume `vq360-ms07_database_data`. Les deux services s’exécutent sans privilèges root. Le port d’écoute hôte se règle avec `MS07_HOST_PORT` dans `.env`. Adapter `MS07_ISSUER` en même temps si l’émetteur local doit refléter le port. Pour un déploiement distant, utiliser un émetteur HTTPS stable et terminer TLS au point d’entrée. `docker compose stop` arrête le projet en conservant son volume.

Le service API expose son JWKS à MS03 sous le nom `ms07-auth` sur le réseau interservices interne
`vq360-auth-services`. PostgreSQL reste sur `vq360-ms07_database`. Démarrer MS07 avant MS03 pour créer
le réseau partagé. L’émetteur configuré reste la valeur à comparer dans les jetons, indépendamment
de l’adresse Docker utilisée pour accéder au JWKS. [Intégration MS03](../ms03-data-engineering/README.md)

## Opérations

| Méthode et chemin | Accès |
| --- | --- |
| `POST /v1/auth/login` et `POST /v1/auth/refresh` | Identifiants humains ou refresh token de la session |
| `POST /v1/auth/service-tokens` | Identifiants techniques |
| `GET /v1/auth/profile`, `PUT /v1/auth/password`, `POST /v1/auth/logout` | Jeton humain pour MS07 |
| `GET /v1/sessions`, `DELETE /v1/sessions/{session_id}` | Jeton humain pour MS07 et propriété de la session |
| `GET /v1/users` | `users:read` |
| `POST /v1/users`, `PUT /v1/users/{user_id}/disabled`, `PUT /v1/users/{user_id}/enabled` | `users:manage` |
| `GET /v1/roles`, `PUT /v1/users/{user_id}/role` | `roles:manage` |
| `GET /v1/security-events` | `audit:read` |

Les réponses d’erreur `401` signalent des identifiants, un jeton ou une session invalides. Les réponses `403` signalent une autorisation insuffisante. Le journal de sécurité contient les actions et des identifiants internes. Les endpoints versionnés désactivent la mise en cache, Uvicorn désactive le journal des accès et les erreurs HTTP excluent les données soumises. Le journal d’audit relève du périmètre de sauvegarde de la base. La rétention des événements, des fenêtres de limitation et des familles expirées relève de l’exploitation.

La CLI `ms07 provision-service svc-example --audience vq360-ms03 --scope datasets:read --secret-file /run/client/credential` provisionne une identité technique. Mettre le secret aléatoire d’au moins 32 caractères à disposition via un montage temporaire en lecture seule du conteneur qui exécute la CLI. L’opérateur distribue ce secret au seul client prévu. La désactivation de l’identité coupe l’émission de nouveaux jetons. Le [contrat JWT](docs/jwt-validation.md) détaille les audiences, les droits et la durée de validité résiduelle.

## Qualification et reprise

Les tests PostgreSQL ciblent la base isolée `ms07_test` et réinitialisent uniquement ses tables d’authentification. Créer cette base une fois après le démarrage initial.

```powershell
docker compose exec -T db psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE ms07_test OWNER ms07"
docker compose --profile test build tests
docker compose --profile test run --rm --no-deps tests
```

Pour vérifier uniquement le contrat cryptographique, exécuter `uv run --locked python -m pytest tests/test_jwt_contract.py`. La qualification de référence utilise Python 3.13 dans Docker et PostgreSQL 17. Les preuves locales et les codes de sortie sont sous `evidence/ms07/` pour L01 et `evidence/ms03-jwt/` pour l’intégration de MS03. Les informations d’avancement sont accessibles depuis le README racine.
### Autorité de session pour MS03

Le profil Compose `authority` lance un écouteur HTTPS sur `ms07-authority:8443`
dans le réseau interservices, sans port hôte. Il utilise le même émetteur, la
même clé de signature et la même base de sessions que l’API publique. Le
[contrat d’introspection](docs/jwt-validation.md) et son
[OpenAPI interne](docs/introspection-openapi.json) décrivent les deux routes.

Depuis la racine du dépôt, préparer un répertoire privé pour les certificats
locaux. Le générateur utilise `cryptography` déjà présent dans l’image MS07.
Il crée une CA locale et deux certificats valables 30 jours, puis génère le
secret du client technique. Il exige un nouveau répertoire et affiche
uniquement les erreurs. Le compte technique de production doit être créé par un
opérateur, après mise à jour de l’API publique MS07 pour reconnaître son audience.

```powershell
New-Item -ItemType Directory -Force .secrets | Out-Null
docker compose -f services/ms07-authentication/compose.yaml build api
docker run --rm --mount "type=bind,source=$($PWD.Path)/.secrets,target=/secrets" --mount "type=bind,source=$($PWD.Path)/services/ms07-authentication/docker,target=/scripts,readonly" --entrypoint python visionquality360-authentication:dev /scripts/init-session-tls.py /secrets/l051
docker compose -f services/ms07-authentication/compose.yaml up -d --no-build --no-deps api
docker compose -f services/ms07-authentication/compose.yaml run --rm --no-deps -v "$($PWD.Path)/.secrets/l051/ms03-service-secret:/run/provisioning-secret:ro" api ms07 provision-service svc-ms03-publication --secret-file /run/provisioning-secret --audience vq360-ms07-ms03-introspection --scope sessions:introspect:ms03
docker compose -f services/ms07-authentication/compose.yaml --profile authority up -d --no-build authority
```

Le processus UID 10001 doit pouvoir lire ses propres fichiers montés. Garder la
clé de chaque écouteur et le secret technique hors Git et accessibles uniquement
aux processus concernés. En déploiement, monter des certificats issus de la PKI
du site avec les mêmes noms DNS et renouveler leur chaîne avant expiration.
