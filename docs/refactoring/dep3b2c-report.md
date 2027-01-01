# DEP.3B.2C — Clôture Kubernetes : passerelle TLS, publication HTTPS interne, MS06 et Prefect

Cluster kind jetable (Terraform, `-var profile=full`), profil `full-gateway` (= `full-orchestration` + passerelle nginx TLS), images locales chargées une à une.
net12 arrêtée après une sauvegarde vérifiée (`VisionQuality-Backups/pre-dep3b2c-20261230`, `ok: true`, 229 s), puis restaurée.
Seuil de démarrage exceptionnel de 5 Gio (décision du propriétaire, 8 Gio rétabli). Preuves : `docs/refactoring/dep3b2c/`.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Passerelle nginx TLS et NetworkPolicy | GO | `deploy/k8s/overlays/full-gateway/` (Deployment non-root, système de fichiers en lecture seule, Service ClusterIP, ConfigMap rendue par `scripts/render_gateway_conf.py` depuis la configuration Docker, liste d'autorisation, limites de débit et en-têtes identiques) ; 16 Services, tous ClusterIP ; routes hors liste → 404 ; `gateway-egress` limité aux niveaux `app`/`data` (8000) et au portail (8080) ; `portal-from-gateway` |
| T2 Certificat publisher et publication HTTPS interne | GO | SAN Kubernetes (`ms03-publisher`, `.vq360`, `.vq360.svc`, `.vq360.svc.cluster.local`) ajoutés dans `init-session-tls.py` ; premier transfert depuis un catalogue vide (nom complet) : 85 références, 83 objets envoyés ; second appel (nom court) : même opération, 0 objet ; adresse IP du Service refusée (`IP address mismatch`) ; sans CA refusé (`CERTIFICATE_VERIFY_FAILED`) ; viewer 403 |
| T3 Portail via la passerelle HTTPS | GO partiel | portail et `runtime-config.json` 200 ; connexion JWT ; RBAC MS07 (401/403/200) ; catalogue Data Studio (vide 200, puis `synthetic-disc` avec Gold et parent Silver) ; RBAC catalogue (401/403) ; prédiction Bottle 200 ; Screw `human_review_required` + `predictive_no_go` ; sans jeton 401. **Chrome non testé** (voir limites) |
| T4 MS06 + Tool Calling MS01 | GO | inspection connue `c65e797f-e417-4be0-a3d0-d1d0b4c756c3` (Bottle, jeton opérateur, `Idempotency-Key`, 201 puis 200 au rejeu) ; MS06 avec Qwen3-VL : appel d'outil `inspections` (source `ms01`, route et empreinte SHA-256 citées, 1 fait) ; demande hors périmètre : `abstention` |
| T5 Cycle Prefect non vide | GO | cycle MS05 réel (`status: succeeded`, flow run Prefect enregistré) ; 1 exécution a synchronisé l'inspection (`fetched: 1`) ; `sources/status` : bottle/operational n=1 ; KPI : 1 inspection ; modèle prédictif : `abstained` (aucune alerte) |
| T6 Preuves, destruction, restauration | GO | `terraform destroy` (4 ressources) ; `l15c_stack.py up` ; `check` OK ; 24 conteneurs (23 sains + `obs-alert-sink`) ; 11/11 cibles ; 35 fichiers gelés identiques ; 150 scores identiques aux références (Bottle 42, Metal Nut 44, Screw 64) |
| T7 Documentation | GO | ce rapport, `docs/kubernetes.md`, matrice pédagogique, README k8s |

25 contrôles sur 25 (`qualify_gateway.py`, `dep3b2c/qualification.json`). La preuve est assemblée en deux exécutions (la seconde avec `--resume`, qui garde les contrôles
déjà passés) : le premier passage a révélé les défauts listés plus bas ; aucun contrôle n'a été affaibli pour passer.

## Défauts trouvés par l'exécution et corrigés

1. nginx ne résout pas les noms courts (pas de domaine de recherche) : `502` partout (`unexpected DNS response`). Le rendu de la configuration utilise désormais les noms complets `*.vq360.svc.cluster.local` et le DNS du cluster `10.96.0.10`.
2. Image nginx épinglée par digest non résolue par containerd (`CreateContainerError`) : alias de la référence `nginx:stable-alpine@sha256:…` ajouté dans le nœud kind (opération locale au cluster jetable).
3. `ms03-api` n'a pas le droit de sortie vers l'éditeur : le client interne est le pod MS01 (même niveau `app` que l'éditeur), la CA publique de session est copiée dans son `/tmp` ; la vérification TLS reste active.
4. `MS01_QUALIFICATION=false` dans les manifestes Kubernetes (volontaire) : l'inspection connue est donc créée en source `operational` dans le cluster jetable (documenté, non changé).
5. Champ du cycle MS05 : `status` et non `state` (script de qualification corrigé).
6. Premier tour MS06 en 503 (modèle froid) : une seule relance prévue dans le script, jamais plus.

## Provenance de l'inspection de qualification

L'inspection `c65e797f-e417-4be0-a3d0-d1d0b4c756c3` a été créée **dans le cluster jetable** (détruit ensuite) par l'utilisateur technique `vq-operator`, produit `bottle`, source `operational`
(`MS01_QUALIFICATION=false` dans les manifestes), image de validation de la cohorte L07 (`evidence/ms04-l07/cohorts/bottle/cohort.json`, empreinte SHA-256 vérifiée avant l'envoi),
clé d'idempotence `dep3b2c-known-bottle-0001`. Elle n'existe ni dans la pile principale ni dans ses volumes ; elle ne constitue pas une inspection industrielle.

## Reproductibilité du chargement des images (DEP.3B.3)

L'alias containerd de l'image nginx épinglée par digest est maintenant produit par `deploy/k8s/scripts/load_images.py` (une image à la fois, refus sous 8 Gio libres, tests hors ligne
`deploy/tests/test_load_images.py`). Cette reproductibilité n'a été vérifiée qu'hors ligne (analyse des références, mode `--dry-run`) : aucune campagne Kubernetes n'a été relancée.

## Ressources

RAM libre mesurée toutes les 2 s : minimum 2,19 Gio, 31 échantillons (≈ 1 min) sous 3 Gio (suspension du chargement d'images), aucun sous 2 Gio ; 2 236 échantillons.

## Limites

- **Chrome** : la CA de qualification de la passerelle n'est pas dans le magasin de confiance Windows (non modifié, conformément à la consigne) ; les contrôles HTTPS utilisent cette CA comme seule ancre, sans contourner la vérification. Le rendu graphique du portail par Chrome via Kubernetes n'est donc pas qualifié.
- Le portail est atteint par `kubectl port-forward svc/gateway` ; aucun Ingress ni LoadBalancer.
- `/ms03/api/v1/info`, `/ms03/api/v1/datasets…` (API de fichiers MS03) et `/studio/` (atelier Docker) ne font pas partie du profil Kubernetes : routes retirées, réponse 404.
- Inspection de test créée en source `operational` dans un cluster jetable : elle ne contamine aucune donnée de la pile principale.
- Un seul nœud, aucun cloud ; ni Ingress contrôleur, ni sauvegarde Kubernetes.
- La CA de qualification est distincte de la CA locale principale ; sa clé privée n'a jamais quitté le dossier temporaire supprimé après génération.

## Reproduire

```
python deploy/k8s/scripts/render_gateway_conf.py --check
kubectl kustomize deploy/k8s/overlays/full-gateway | python deploy/k8s/scripts/audit_manifests.py
python deploy/k8s/scripts/rollout.py apply --stage 8 --overlay full-gateway   # après les artefacts (load_artifacts.py)
python deploy/k8s/scripts/qualify_gateway.py --password-file <hors-Git> --work <dossier-temporaire>
```
