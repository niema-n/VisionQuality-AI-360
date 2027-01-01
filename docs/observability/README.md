# Observabilité VisionQuality AI 360 (L16.1)

Statut : **déployée dans la pile principale** (L16.1B, images `:net11`, projet Compose `vq360-l15c-obs`) après qualification en pile isolée (`docker/net4`). Les fonctionnalités métier sont gelées : cette phase n'ajoute que des mesures.

## Contrat de métriques commun

| Règle | Détail |
|---|---|
| Format | Exposition texte Prometheus 0.0.4, `/metrics` de chaque API, servi par un middleware ASGI placé à l'extérieur de la pile |
| Nommage | `vq360_<domaine>_<nom>` ; les compteurs finissent par `_total` ; durées en secondes, tailles en octets |
| Labels communs | `service`, `job` et `instance` sont ajoutés par Prometheus au scrape, jamais par l'application |
| Origine des données | `data_origin` ∈ `production`, `simulation`, `qualification` (vidéo : `simulation`, `physical_unverified`). Les tableaux de bord et la règle de dérive excluent la simulation de la production |
| Cardinalité | Noms de labels interdits à la déclaration : utilisateur, jeton, `jti`, chemin, URL, empreinte, session, adresse IP, etc. Valeurs hors liste autorisée ou ressemblant à un jeton (`eyJ…`) ramenées à `other` ; plafond de séries par métrique (200), le dépassement est regroupé sous `overflow` et compté |
| Routes | Gabarit de route (`/v1/items/{id}`), jamais le chemin réel ; routes inconnues sous `unmatched` |
| Auto-surveillance | `vq360_metrics_collect_errors_total`, `vq360_metrics_series_overflow_total`, `vq360_metrics_auth_failures_total` |
| Interrupteur | `VQ360_METRICS_ENABLED=false` neutralise toutes les mesures |

La bibliothèque (`vq360_observability`, bibliothèque standard seule, aucune dépendance nouvelle) est livrée dans la distribution déjà partagée `vq360-jwt-contract`. Le vérificateur JWT n'est pas modifié : les 401 et 403 sont comptés au niveau HTTP.

Familles : HTTP et processus pour les 7 services ; MS01 inspections et revues ; MS02 analyses, inférence, détections, vidéo (sessions, images, pistes, abstentions) ; MS03 catalogue PostgreSQL et publications ; MS04 versions, déploiements, sonde MLflow ; MS05 cycles, sources, dérive, alertes qualité, rapports prédictifs ; MS06 tours de conversation ; MS07 erreurs d'authentification et évènements d'audit (sans identité). Les compteurs dont le travail se fait dans un autre processus (worker MS05, audit MS07, PostgreSQL de MS03) sont lus dans leur base au moment du scrape, avec un cache de 10 à 15 s.

`observability/check_contract.py` vérifie que chaque métrique utilisée par un tableau de bord ou une règle est déclarée par un service (mode statique) et exposée dans des relevés réels (`--live`). Il échoue sur un label interdit.

## Sécurité

- `/metrics` : **404** si aucun jeton de scrape n'est configuré (fermé par défaut) ; **401** si le jeton manque ou est faux (un jeton utilisateur n'est pas un jeton de scrape) ; comparaison à temps constant ; `Cache-Control: no-store`. Le jeton (≥ 32 caractères) vient d'un fichier monté en lecture seule (`VQ360_METRICS_TOKEN_FILE`), généré par `net4.py init` (`evidence/net4/state/secrets/metrics-token`, ignoré par Git).
- Aucun port de Prometheus, Alertmanager, cAdvisor ni du récepteur n'est publié ; seul Grafana écoute, sur `127.0.0.1`. Grafana : mot de passe administrateur lu dans un fichier secret, accès anonyme et inscription désactivés, télémétrie et recherche de mises à jour désactivées, tableaux de bord en lecture seule, plugins non administrables.
- Conteneurs : `no-new-privileges`, `cap_drop: ALL` (sauf cAdvisor, qui lit la vue cgroup de l'hôte en lecture seule et n'est pas privilégié), limites de mémoire, versions verrouillées par digest. Prometheus sans `--web.enable-lifecycle` ni API d'administration.
- Aucune valeur secrète, aucun identifiant utilisateur et aucun label non borné dans les expositions relevées (0 occurrence).

## Règles d'alerte techniques (23)

Toutes sont des alertes de **fonctionnement**. Aucune ne concerne la conformité d'une pièce et aucune notification industrielle n'est émise : l'unique récepteur est un récepteur local qui journalise.

| Règle | Seuil | Justification |
|---|---|---|
| `VQTargetDown` (critique) | `up == 0` pendant 1 min | trois scrapes manqués à 15 s |
| `VQHighErrorRatio` (critique) | 5xx > 5 % sur 5 min, trafic ≥ 3 requêtes/min, 5 min | un taux plus bas est du bruit ; le trafic minimal évite qu'une requête isolée déclenche |
| `VQHighLatencyP95` | p95 > 1 s pendant 10 min (hors MS02 et MS06) | latence interactive du portail |
| `VQVisionLatencyP95` | p95 MS02 > 6 s | le délai MS01 → MS02 est de 10 s ; 60 % laisse une marge avant dépassement |
| `VQAssistantTurnLatencyP95` | p95 d'un tour MS06 > 90 s | modèle local sur CPU ; seuil large, propre à l'assistant |
| `VQVisionCapacityReached` | tout refus `analysis_capacity_reached` | signal de saturation, pas un défaut pièce |
| `VQVideoFramesDropped` | > 30 % d'images abandonnées sur 10 min, au moins 20 images | contre-pression sérieuse seulement |
| `VQModelsNotReady` | aucun modèle prêt pendant 5 min | |
| `VQQualityCycleStale` | dernier cycle réussi il y a plus de 1 800 s | le cycle est planifié toutes les 10 min : trois cycles manqués |
| `VQQualitySourceDown` | source MS05 indisponible 10 min | |
| `VQDriftDetectedProduction` | dérive `production` pendant 1 h | exclut la simulation ; signal statistique sans valeur industrielle |
| `VQModelTrackingDown`, `VQCatalogueDown` | indisponibles 3 min | |
| `VQDataOperationsFailed` | opération de publication en échec 15 min | |
| `VQLoginFailureBurst` | ≥ 4 échecs de connexion en 5 min | MS07 verrouille une identité après 5 échecs : le seuil signale l'approche du verrouillage |
| `VQRefreshReuseDetected` (critique) | tout rejeu de jeton de rafraîchissement | la famille de sessions est révoquée ; enquête requise |
| `VQRateLimited` | ≥ 5 refus 429 en 10 min | insistance après verrouillage |
| `VQSustainedUnauthorized` | 401 > 0,5/s pendant 10 min | |
| `VQMetricsAuthFailures` | tout refus d'accès à `/metrics` | mauvais jeton ou mauvaise configuration |
| `VQMetricsCollectErrors`, `VQMetricsSeriesOverflow` | toute occurrence | l'observabilité se surveille elle-même |
| `VQContainerMemoryHigh` | > 90 % de la limite pendant 10 min | risque d'arrêt par manque de mémoire |
| `VQContainerRestarting` | plus d'un redémarrage en 15 min | |

Alertmanager regroupe par `alertname` et `service`, route les critiques séparément (rappel toutes les heures) et inhibe les autres alertes d'un service dont la cible est injoignable. Les seuils sont des choix d'ingénierie, pas des mesures : ils n'ont pas été calibrés sur un trafic de production, qui n'existe pas encore.

## Tableaux de bord

Cinq tableaux provisionnés automatiquement dans le dossier « VisionQuality AI 360 », générés par `observability/grafana/build_dashboards.py` : Infrastructure, Microservices, Computer Vision / IA, Data Engineering / MLOps, Sécurité. Les deux derniers du domaine métier ont une variable « Origine des données ».

## Pile principale et lanceur portable

- **Pile principale** : `python services/visionquality-frontend/deploy/l15c_stack.py up` démarre les sept API en `:net11` et le profil (défaut `L15C_OBSERVABILITY=on`). Grafana : `http://127.0.0.1:3300` (utilisateur `admin`, mot de passe dans `services/visionquality-frontend/deploy/.state/observability/grafana-admin`, ignoré par Git). `l15c_stack.py check` couvre aussi les conteneurs d'observabilité (27 services). Les secrets (jeton de scrape et mot de passe Grafana) sont générés au premier démarrage.
- **Retour arrière** : `L15C_OBSERVABILITY=off python …/l15c_stack.py up` remet les images d'avant (aucun volume touché) ; puis `docker compose -p vq360-l15c-obs down` arrête le profil (les trois volumes d'observabilité sont conservés).
- **Autorité MS07** (HTTPS 8443) : supervisée par un second job (`observability/compose.authority.yaml`) avec le CA de session ; ses métriques d'audit sont écartées pour ne pas les compter deux fois.
- **Lanceur portable** : `.\start.ps1 -WithObservability` ou `bash start.sh --with-observability` démarre le profil en plus de la plateforme ; `stop` l'arrête sans supprimer de volume.

## Démarrage (pile isolée)

```
VQ360_IMAGE_TAG=net11 VQ360_OBSERVABILITY=1 python docker/net4/net4.py init
VQ360_IMAGE_TAG=net11 VQ360_OBSERVABILITY=1 python docker/net4/net4.py up ms07
VQ360_IMAGE_TAG=net11 VQ360_OBSERVABILITY=1 python docker/net4/net4.py up ms04-tracking ms04-registry ms03 ms01 ms02 ms05 ms06

export VQ360_METRICS_TOKEN_FILE=<chemin absolu de evidence/net4/state/secrets/metrics-token>
export VQ360_GRAFANA_SECRET_FILE=<chemin absolu d'un fichier contenant le mot de passe administrateur>
export VQ360_SERVICES_NETWORK=vq360-net4-services VQ360_OBS_PROJECT=vq360-net4-obs
docker compose -f observability/compose.yaml up -d      # Grafana : http://127.0.0.1:3300 (utilisateur admin)
```

Si Docker répond « all predefined address pools have been fully subnetted », ajouter `-f observability/compose.subnet.yaml` avec `VQ360_OBS_SUBNET=<sous-réseau libre /28>`.

## Contrôles

```
docker run --rm -v <repo>/observability/prometheus:/p:ro --entrypoint /bin/promtool prom/prometheus:v3.17.0 check rules /p/rules/vq360.rules.yml
docker run --rm -v <repo>/observability/prometheus:/p:ro --entrypoint /bin/promtool prom/prometheus:v3.17.0 test rules /p/tests/vq360.rules.test.yml
python observability/check_contract.py [--live relevé.txt ...]
python observability/qualify_dashboards.py http://127.0.0.1:3300 <fichier mot de passe>
```

## Limites

- Le serveur MLflow (`ms04-tracking`) n'est pas instrumenté ; son état est seulement sondé par MS04 (`vq360_model_tracking_up`, alerte `VQModelTrackingDown` éprouvée). Arrêter MLflow rend aussi MS02 non prêt.
- Le job de l'autorité MS07 n'a pas été qualifié en pile isolée (non joignable depuis son réseau) mais directement dans la pile principale.
- Les métriques de vidéo, de dérive et d'erreurs de vision n'ont reçu aucun trafic réel pendant la qualification (voir le rapport) : leur code est couvert par des tests unitaires, pas par un scénario de bout en bout.
- Les seuils d'alerte n'ont pas été calibrés sur du trafic réel.
- Aucune notification externe : un canal (courriel, messagerie) demanderait une décision et des secrets.
