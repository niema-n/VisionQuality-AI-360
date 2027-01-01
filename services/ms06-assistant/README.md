# MS06 · Assistant IA multimodal

MS06 consulte les services VisionQuality à partir d’une conversation privée.
Les constats métier restent associés à leur endpoint, à la date de consultation
et à l’empreinte SHA-256 du JSON transmis. Les observations du modèle local
apparaissent comme hypothèses. Les recommandations demandent une validation
humaine. Pour Screw, la qualification prédictive reste NO-GO et la révision
humaine est obligatoire. [Sélection L13](docs/l13-selection.md)

## Démarrage

Ollama doit servir `qwen3-vl:2b-instruct` avec le digest qualifié. Le service
utilise `http://host.docker.internal:11434` sur Docker Desktop. Pour une autre
installation, renseigner `MS06_OLLAMA` avec l’origine du serveur Ollama local.
Le fichier Compose utilise le réseau interne d’authentification pour MS01 à
MS05 et JWKS. Les valeurs `VQ360_AUTH_NETWORK`, `MS06_ISSUER` et `MS06_MS03`
permettent d’adapter l’installation. La commande suivante utilise la pile QA
et son sous-réseau dédié, défini dans `evidence/ms06-l14/network.yaml`.

```powershell
$env:VQ360_AUTH_NETWORK = 'vq360-l11-auth'
$env:MS06_ISSUER = 'http://127.0.0.1:8124'
docker compose -p vq360-ms06-l14-qa -f services/ms06-assistant/compose.yaml -f evidence/ms06-l14/network.yaml up -d --build --wait
```

Le port direct `127.0.0.1:8106` expose les sondes de santé et OpenAPI. Via la
gateway TLS MS01, le préfixe des routes métier est `/ms06`. Le volume `history`
conserve les conversations. `GET /health/ready` contrôle SQLite et la présence
du digest sélectionné dans Ollama. Une perte d’Ollama préserve l’accès à
l’historique, et les tours dépendants du modèle s’abstiennent.

## API

| Route directe | Droit MS06 | Résultat |
| --- | --- | --- |
| `GET /v1/conversations` | `diagnostics:read` | Conversations du sujet JWT |
| `GET /v1/conversations/{id}` | `diagnostics:read` | Historique du propriétaire |
| `POST /v1/conversations` | `diagnostics:create` | Crée une conversation avec `title` |
| `POST /v1/conversations/{id}/turns` | `diagnostics:create` | Traite `message` et une pièce jointe facultative |
| `DELETE /v1/conversations/{id}` | `diagnostics:create` | Efface la conversation du propriétaire |

`Authorization` porte un Bearer humain d’audience `vq360-ms06`. Pour appeler
un service métier, le client fournit le Bearer humain du même sujet et de
l’audience correspondante dans `X-MS01-Authorization` à `X-MS05-Authorization`.
Le client obtient ces jetons auprès de MS07 comme pour une consultation directe.
Un accès métier reste soumis aux droits de l’audience et au contrôle de
visibilité du service source. Les jetons, pièces jointes et données collectées
pour un tour restent en mémoire. L’historique conserve les messages, les
références et les observations du tour, avec 50 conversations par utilisateur
et 100 tours par conversation. Les JWT conservent la fenêtre de lecture de MS07
de 300 secondes au maximum.

Un tour accepte une pièce jointe avec les propriétés `media_type` et
`content_base64`. MS06 accepte les images PNG et JPEG jusqu’à 1 Mio et les
documents texte UTF-8, Markdown, CSV ou PDF textuel jusqu’à 256 Kio. Il analyse au plus les quatre premières
pages PDF et 5 000 caractères. Les PDF scannés demandent une extraction de
texte préalable. Pour lancer une inférence MS02 en mémoire, renseigner le code
`product` avec l’image et le jeton MS02 disposant de `inspections:create`.

Les appels utilisent des chemins et des arguments prédéfinis, sans redirection
ni outil réseau généraliste. Les contenus de pièces jointes et réponses métier
ne pilotent aucun outil. Une consultation inaccessible est signalée dans
`limitations`. `facts` donne l’extrait obtenu et `sources` sa provenance.
`hypotheses` est réservé aux observations expérimentales. La réponse
`abstention` couvre les sources inaccessibles, les données insuffisantes et les
plans rejetés. Les prévisions interrogent la source opérationnelle MS05.

## Tests

```powershell
uv run --project services/ms06-assistant pytest -q services/ms06-assistant/tests
uv run --project services/ms06-assistant ruff check services/ms06-assistant
docker compose -f services/ms06-assistant/compose.yaml config --quiet
```

Les preuves de qualification CPU et Docker restent sous `evidence/ms06-l13/`
et `evidence/ms06-l14/`.
