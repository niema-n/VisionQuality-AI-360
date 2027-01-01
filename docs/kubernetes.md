# Kubernetes, kind et Terraform (L16.3, DEP.3B.1, DEP.3B.2, DEP.3B.2B)

Périmètre : un cluster **kind** jetable (un nœud, Kubernetes 1.37), créé et détruit par **Terraform**, dans lequel le **profil léger**
(MS07 avec PostgreSQL, et le portail) a été déployé et qualifié. Le profil complet est écrit mais **n'a pas été démarré**.
Rien n'a été publié ni poussé, la pile Docker principale (`net11` à l'époque de L16.3) n'a pas été touchée, et aucun service cloud n'est utilisé.

## Ce qui est qualifié, et ce qui ne l'est pas

| Élément | Statut |
|---|---|
| Profil léger : MS07 (API JWT/RS256 + PostgreSQL + Job de migration), portail, NetworkPolicies, quota | **Qualifié** dans kind (12 contrôles sur 12, `docs/refactoring/l16-3/qualification.json`) |
| Profil complet : MS01, MS02, MS03, MS04 (registre + MLflow), MS05, MS06 | **Écrit, validé par le serveur d'API** (`kubectl apply --dry-run=server`), **jamais démarré, non qualifié** |
| Profil complet (DEP.3B.1) : images actuelles (`net12` pour MS07, MS02, portail), autorité MS07 en HTTPS, 8 identités techniques, MinIO, migrations et publisher MS03, DVC (modèle suspendu), 7 microservices | **Écrit** ; `kustomize build`, `audit_manifests.py` (0 problème) et `kubectl apply --dry-run=server` réussis sur un cluster kind jetable (détruit ensuite) ; **démarré et qualifié partiellement en DEP.3B.2** (voir la dernière section) |
| Clés API MS07 | Livrées par l'image `net12` de MS07 (migration 0005 appliquée par le Job de migration) ; non exercées dans Kubernetes |
| DVC | Job `ms03-dvc` suspendu par défaut ; image `vq360-ms03-dvc:net12` construite et Job exécuté en DEP.3B.2 (`dvc --version`) ; aucune publication de jeu de données |
| MS02 | Les poids (PatchCore, détecteur) ne sont pas distribués : volumes vides, le service ne peut que s'abstenir |
| MS05 | Profil optionnel `overlays/full-orchestration` : serveur Prefect (PVC `prefect-home`) et worker, qualifiés en DEP.3B.2B ; sans lui Prefect reste embarqué éphémère ; pas d'Evidently dédié |
| MS06 | Overlay `full-assistant` : appel direct de `host.docker.internal:11434` (Ollama inchangé sur 127.0.0.1), sortie limitée à `192.168.65.254/32` ; MS06 prêt ; aucun modèle dans le cluster |
| Passerelle TLS (nginx), Prometheus/Grafana | Non traduits |
| Ingress, stockage réseau, cluster multi-nœuds, HA | Hors périmètre (kind, un nœud) |

Le **JWT n'est donc validé de bout en bout que par MS07 lui-même** (émission, JWKS, contrôle d'accès par rôle). La validation par un
second service dans Kubernetes n'a pas été démontrée (MS01 et MS03 demandent des éléments non traduits).

## Configurations testées et pile Docker déployée (mise à jour L17.B.1bis)

Les deux ne sont pas alignées :

| | Pile Docker principale (déployée, état gelé) | Manifestes Kubernetes (`deploy/k8s`) |
|---|---|---|
| Étiquettes d'images | portail `net17`, MS02 et MS06 `net16`, MS05 `net13`, MS07 `net12`, MS01, MS03 et registre MS04 `net11`, workbench `net18` | `net11` et `net12` seulement (MS07, MS02 et portail en `net12`, les autres en `net11`) |
| Vérification | 24 conteneurs sains, 11 cibles Prometheus, 150 scores, recette navigateur | qualifié dans des clusters kind **jetables**, détruits après qualification (DEP.3B.2, 2B, 2C) ; profil complet jamais conservé |
| Observabilité, vidéo, qualité prédictive, module de labels (MS05 `net13`), correctifs de L16.F | présents | **non qualifiés dans Kubernetes** : les manifestes n'ont pas été mis à jour vers ces étiquettes |

Aucune qualification Kubernetes ne couvre donc les images `net13` à `net17`. Relancer la qualification exigerait de mettre à jour les étiquettes puis de rejouer les étapes DEP.3B.2.

## Outils (installés dans `.tools/`, ignoré par Git, sans installation système)

| Outil | Version | Vérification |
|---|---|---|
| kind | 0.33.0 | SHA-256 comparé à `kind-windows-amd64.sha256sum` de la release |
| Terraform | 1.17.3 | SHA-256 comparé à `terraform_1.17.3_SHA256SUMS` (la signature GPG n'a pas été vérifiée) |
| kubectl | 1.36.1 (fourni par Docker Desktop) | écart d'une version mineure avec le serveur 1.37 : accepté |
| Image de nœud | `kindest/node:v1.37.0@sha256:a1ed56cf…580ae5` | épinglée par digest, celle par défaut de kind 0.33.0 |
| Fournisseurs Terraform | `tehcyx/kind` 0.13.0, `hashicorp/kubernetes` 3.6.0 | versions exactes et `.terraform.lock.hcl` (windows_amd64, linux_amd64, darwin_arm64) |

## Commandes

```bash
export PATH="$PWD/.tools/bin:$PATH"            # kind et terraform locaux
# Docker Desktop épuise ici ses plages d'adresses : créer d'abord le réseau de kind avec un sous-réseau explicite (voir Limites)
docker network create -d bridge --ipv6 --subnet 10.238.60.0/24 --subnet fc00:f853:ccd:e793::/64 kind
cd deploy/terraform && terraform init && terraform plan -out vq360.tfplan && terraform apply vq360.tfplan
cd ../.. && kubectl --context kind-vq360 apply -f deploy/k8s/base/namespace.yaml
python deploy/k8s/scripts/gen_secrets.py                       # secret ms07-secrets (valeurs jamais affichées)
python deploy/k8s/scripts/load_images.py --overlay light          # kind load docker-image échoue avec le magasin containerd de Docker ; une image à la fois, refus sous 8 Gio libres, alias containerd des images épinglées par digest (nginx)
kubectl --context kind-vq360 apply -k deploy/k8s/overlays/light
python deploy/k8s/scripts/qualify.py --reset                   # qualification (recrée la base MS07 du cluster jetable)
cd deploy/terraform && terraform destroy                        # supprime le cluster ; le réseau docker `kind` reste (à supprimer à la main)
```

## Conception

- **Namespace `vq360`** (kustomize) : Pod Security `restricted` appliquée, `ResourceQuota` et `LimitRange`. Terraform possède un autre namespace (`vq360-platform`, quota et valeurs par défaut) afin que les deux outils ne se disputent pas la même ressource.
- **Pods** : utilisateur non root (mêmes UID que Docker), système de fichiers racine en lecture seule, capacités supprimées, `seccomp RuntimeDefault`, jeton de compte de service non monté, `/tmp` en `emptyDir`.
- **Sondes** : démarrage, disponibilité et vivacité sur `/health/ready` et `/health/live` (MS07), `/` (portail), `pg_isready` (PostgreSQL).
- **Données** : PVC (`volumeClaimTemplates` pour PostgreSQL), classe de stockage `standard` de kind.
- **Secrets** : un `Secret` `ms07-secrets` créé par `gen_secrets.py` à partir des fichiers produits par `ms07 init-secrets` dans un conteneur jetable ; jamais écrits dans Git. Les Secrets Kubernetes ne sont qu'encodés en base64 dans etcd (pas de chiffrement au repos dans kind).
- **Isolation réseau** : refus par défaut en entrée et en sortie, puis seuls les flux nécessaires (DNS, API vers base, services vers MS07, portail). La qualification vérifie qu'une connexion interdite **échoue réellement** ; ici kindnet applique les NetworkPolicies.
- **Émetteur JWT** : `MS07_ISSUER=http://127.0.0.1:9234`, comme dans la pile Docker. MS07 n'accepte une URL non HTTPS que sur la boucle locale ; l'émetteur est un identifiant, les services récupèrent la clé à `ms07-auth:8000`.

## Limites et points d'attention

- Le réseau Docker `kind` est créé à la main avec le sous-réseau `10.238.60.0/24` : Docker Desktop signale « all predefined address pools have been fully subnetted » sur ce poste et `kind`/Terraform ne pouvaient pas le créer.
- `kind load docker-image` échoue avec le magasin d'images containerd de Docker (`content digest … not found`) : import par `docker save | ctr images import`.
- Une seule `réplique` par service ; la mise à jour progressive est validée par 3 contrôles de disponibilité seulement.
- Le serveur de métriques n'est pas installé : les ressources sont lues avec `docker stats` et `crictl stats`.
- Terraform : état local (`*.tfstate`, ignoré par Git). Aucun module distant, aucun secret.
- Le profil complet exigerait environ 6 à 8 Gio de RAM supplémentaires ; il n'a pas été lancé (voir le rapport).

## DEP.3B.1 : profils, déploiement progressif et contrôles

- **Profils** : `light` (MS07 + PostgreSQL + portail, qualifié), `full` (quota relevé à 32 CPU / 12 Gi de limites, 60 pods) et `full-assistant` (+ MS06 vers l'Ollama de l'hôte). Le quota Terraform du profil complet est aligné sur le correctif kustomize ; la variable `assistant` (défaut `false`) étiquette l'espace de noms.
- **Secrets** : `python deploy/k8s/scripts/gen_secrets.py --profile full` génère localement `ms07-session-tls`, `ms07-service-credentials` (8 identités) et `ms03-secrets`, sans jamais afficher de valeur ; `--dry-run` n'affiche que les noms de clés. Le secret du publisher MS03 est identique à l'identifiant de l'identité `svc-ms03-publication`.
- **Contrôles statiques** : `python deploy/k8s/scripts/audit_manifests.py < manifest.yaml` (non-root, seccomp, capacités retirées, système de fichiers racine en lecture seule, images épinglées, requêtes/limites, probes, Secrets/ConfigMaps/PVC référencés, default-deny, limites déclarées contre le quota). Résultat : 0 problème pour les trois profils.
- **Déploiement progressif** : `python deploy/k8s/scripts/rollout.py plan` puis `apply --stage N [--dry-run]` (étapes 0 à 7 : base et profil léger, autorité et identités MS07, catalogue MS03, MS04 et MLflow, MS02, MS01, MS05 et MS06, publisher et DVC facultatifs). Requêtes mémoire cumulées déclarées : 448 Mi à l'étape 0, 2 784 Mi à l'étape 6.
- **Validation réalisée** : `kustomize build` (19, 64 et 66 objets), `terraform fmt`/`init`/`validate`, `apply --dry-run=server` des trois overlays et de chaque étape sur un cluster kind créé puis détruit par Terraform. Aucun pod du profil complet n'a été démarré.

## DEP.3B.2 : qualification réelle du profil complet

Détails, mesures et limites dans `docs/refactoring/dep3b2-report.md` et `docs/refactoring/dep3b2/`. Résultat : sept microservices démarrés dans kind
(étapes 0 à 6), 17 contrôles sur 17 (`deploy/k8s/scripts/qualify_full.py` : JWT/RBAC, autorité MS07 en TLS vérifié, clé API de bout en bout,
inférences MS02 sur poids gelés vérifiés par SHA-256, Screw `human_review_required`, catalogue MS03 protégé, MS05 protégé), persistance après
suppression de pods, mise à jour progressive et retour arrière de MS02, portail 200. **Non qualifiés** : publication MS03 (racines Silver/Gold
absentes), Prefect (embarqué éphémère), consultation MS06 avec Qwen3-VL (mémoire). Le profil complet reste donc « qualifié partiellement ».

## DEP.3B.2B : clôture

Détails dans `docs/refactoring/dep3b2b-report.md`. Qualifiés : publication HTTPS MS03 depuis un catalogue vide (11 contrôles sur 11, `qualify_publication.py`),
DVC avec restauration (`qualify_dvc.py`), Prefect serveur et worker avec historique persistant, consultation MS06 avec Qwen3-VL et appel d'outil MS04,
chargement vérifié des artefacts (`load_artifacts.py`). Profil : `kubectl kustomize deploy/k8s/overlays/full-orchestration`. **Non qualifié** :
portail derrière une passerelle Kubernetes (aucune passerelle dans les manifestes), consultation MS01 par l'assistant.

## DEP.3B.2C : passerelle TLS et clôture

Détails dans `docs/refactoring/dep3b2c-report.md`. Profil `kubectl kustomize deploy/k8s/overlays/full-gateway` (= `full-orchestration` + passerelle nginx TLS,
étape 8 de `rollout.py`). La configuration nginx est rendue depuis celle de la pile Docker (`scripts/render_gateway_conf.py --check`) : mêmes routes autorisées,
limites de débit et en-têtes, noms de Services complets (nginx ne complète pas les noms courts). Aucun microservice n'est exposé : tous les Services sont ClusterIP et
seul `gateway` (étiquette `role: gateway`) joint le portail et les niveaux `app`/`data`. Certificat publisher avec SAN Kubernetes. Qualifiés (25 contrôles sur 25,
`scripts/qualify_gateway.py`) : portail, connexion et RBAC via la passerelle en HTTPS strict (CA de qualification distincte de la CA principale), catalogue Data Studio, prédiction
Bottle et restriction Screw, publication HTTPS interne depuis un catalogue vide (85 références, 83 objets, idempotence, viewer 403), MS06 avec appel d'outil MS01 et abstention,
cycle Prefect non vide. **Non qualifié** : rendu Chrome via Kubernetes (CA de qualification absente du magasin Windows, non modifié), Ingress, multi-nœuds.
