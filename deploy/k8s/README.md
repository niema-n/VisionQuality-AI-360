# Kubernetes (kind) et Terraform - VisionQuality AI 360 (L16.3, DEP.3B.1, DEP.3B.2, DEP.3B.2B)

Voir `docs/kubernetes.md` pour la documentation complète, les preuves et les limites.

```
deploy/k8s/base/                 namespace + quota, MS07 (PostgreSQL, migration, API), portail, NetworkPolicies  (profil léger)
deploy/k8s/services/full/        MS01..MS07 + MinIO + autorité MS07 TLS + identités techniques (profil complet : NON démarré, NON qualifié)
deploy/k8s/overlays/{light,full,full-assistant,full-orchestration,full-gateway} kustomize (full-assistant : MS06 vers l'Ollama de l'hôte ; full-orchestration : + Prefect ; full-gateway : + passerelle nginx TLS, étape 8, voir `scripts/render_gateway_conf.py`)
deploy/k8s/scripts/              gen_secrets.py --profile light|full (secrets, jamais affichés), qualify.py (profil léger),
                                 audit_manifests.py (contrôles statiques), rollout.py (déploiement progressif en 8 étapes),
                                 qualify_full.py (qualification réelle du profil complet, DEP.3B.2),
                                 load_artifacts.py, qualify_publication.py, qualify_dvc.py (DEP.3B.2B)
deploy/terraform/                modules kind-cluster et platform-namespace, fournisseurs verrouillés
```
