# DEP.3B.2 — Qualification réelle du profil complet dans Kubernetes (kind)

Cluster jetable créé et détruit par Terraform (`-var profile=full`), images locales chargées une à une, étapes 0 à 7 de `rollout.py`.
Conditions : seuil RAM exceptionnel de 5 Gio pour le démarrage (décision du propriétaire, limitée à cette phase, 8 Gio rétabli), suspension sous 3 Gio, arrêt sous 2 Gio.
La pile VisionQuality net12 a été arrêtée après une sauvegarde vérifiée (`VisionQuality-Backups/pre-dep3b2-20261230`) puis restaurée.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 RAM, disque, réseaux, sauvegarde, arrêt de net12 | GO | sauvegarde `ok: true` (13 archives SHA-256, dumps PostgreSQL restaurés) ; RAM libre 5,0 à 7,3 Gio ; 3,17 Gio au minimum pendant 72 min, aucun échantillon en suspension ni en arrêt (2 122 mesures toutes les 2 s) |
| T2 Image DVC `net12` et Job | GO partiel | image construite depuis `services/ms03-data-engineering/dvc-tool` ; Job `ms03-dvc` exécuté dans le cluster (`dvc --version` : 3.67.1). **Qualification avec synthetic-disc non faite** : pas de racines de données dans le cluster |
| T3 Déploiement progressif 0 à 7 | GO | étapes 0 à 6 saines (pods, probes, PVC, migrations, NetworkPolicies, quota) ; étape 7 : publisher non prêt (voir limites), DVC exécuté |
| T4 Sept microservices, JWT/RBAC, API Key, TLS, MLflow | GO partiel | `qualify_full.py` : **17 contrôles sur 17**, deux fois (avant et après suppression de pods) ; **publication MS03 non qualifiée** ; Prefect embarqué seulement |
| T5 Artefacts gelés en lecture seule, inférence MS02 | GO | 4 poids et `frozen-l08.json` identiques au manifeste SHA-256 ; détecteur identique à la source (SHA-256) ; PVC montés en lecture seule ; inférences Bottle et Metal Nut 200, Screw `human_review_required` / `predictive_no_go` |
| T6 full-assistant avec Ollama | GO partiel | MS06 prêt (200) via `host.docker.internal:11434`, Ollama inchangé (127.0.0.1) ; **consultation réelle Qwen3-VL non lancée** (la mémoire passerait sous le seuil d'arrêt de 2 Gio) |
| T7 Portail, pods, persistance, rolling update, rollback | GO | portail 200 (via `port-forward`, NetworkPolicy `portal-ingress` active) ; suppression de `ms03-db`, `ms03-minio`, `ms04-registry`, `mlflow` ; mise à jour progressive de MS02 puis `rollout undo` ; 17/17 après |
| T8 Preuves, destruction, restauration net12 | GO | cluster détruit par `terraform destroy` ; `l15c_stack.py up` ; `check` OK ; 24 conteneurs (23 sains + `obs-alert-sink`) ; 11 cibles sur 11 ; 35 fichiers gelés identiques ; 150 scores identiques (42, 44, 64) |
| T9 Documentation et commit | GO | ce rapport, `docs/kubernetes.md`, matrice pédagogique |

## Défauts de manifeste trouvés et corrigés par l'exécution réelle

Aucun n'était visible au dry-run de DEP.3B.1 :
1. `ms07-provision-identities` : `ms07 provision-service` prend l'identité en argument positionnel (et non `--username`).
2. MS04, MS01 et MS05 : la CA de l'autorité et les identifiants des identités techniques n'étaient pas montés (volume projeté ajouté).
3. MS02 : en-tête `Host` des probes (MS02 n'accepte que ses noms de service : sinon HTTP 400) ; PVC `ms02-models` et `ms02-detector` en lecture seule remplis à la main.
4. MS04 : un volume de gouvernance neuf donne `inventory_not_ready` (503) ; la gouvernance, le suivi MLflow et les artefacts (437 Mo) sont copiés depuis la pile Docker en lecture seule, empreintes de dossiers identiques.
5. MS06 : le Service `ExternalName` `ollama` est refusé par Ollama (403, en-tête `Host`) ; l'overlay appelle directement `host.docker.internal` et limite la sortie à `192.168.65.254/32`, port 11434.

## Ce qui reste éphémère ou non qualifié

- **Publication MS03 (publisher, DVC avec jeu synthétique)** : le publisher répond 503 à sa readiness car les racines Silver/Gold ne sont pas montées ; non qualifié. Le catalogue est vide (0 jeu).
- **Prefect** : embarqué et éphémère (`PREFECT_HOME=/tmp/prefect`), pas de serveur ni de worker ; non qualifié.
- **MS06** : joignabilité d'Ollama prouvée, consultation avec Tool Calling non exécutée.
- Les volumes du cluster (PostgreSQL, MinIO, MLflow, MS04, PVC d'artefacts) sont perdus à `terraform destroy`.
- Un seul nœud ; pas d'Ingress ; les poids ne sont pas redistribués (copie locale, jamais publiée).
- Le chargement des images passe par `ctr images import` (`kind load` échoue avec le magasin containerd de Docker).

## Reproduire

```bash
export PATH="$PWD/.tools/bin:$PATH"
cd deploy/terraform && terraform apply -var profile=full && cd ../..
kubectl --context kind-vq360 apply -f deploy/k8s/base/namespace.yaml
python deploy/k8s/scripts/gen_secrets.py --profile full
python deploy/k8s/scripts/rollout.py apply --stage 6 --overlay full-assistant     # images à charger avant chaque étape
python deploy/k8s/scripts/qualify_full.py --skip-assistant --password-file <fichier hors Git>
cd deploy/terraform && terraform destroy -var profile=full
```
