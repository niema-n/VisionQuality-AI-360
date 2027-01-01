# DEP.3B.1 — Finalisation Kubernetes et Terraform

Périmètre : manifestes, Terraform et contrôles statiques. **Aucun pod du profil complet n'a été démarré**, la pile principale (net12) n'a pas été arrêtée ni modifiée. La qualification réelle est DEP.3B.2 (non commencée).

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Réserves L16.3 et inventaire | GO | `docs/kubernetes.md` (tableau des réserves), cluster `vq360` absent au départ, RAM libre ≈ 7,5 Go |
| T2 Sept microservices, versions actuelles, TLS, identités MS07, clés API | GO partiel | images `net12` (MS07, MS02, portail) ; autorité MS07 HTTPS ; 8 identités techniques ; clés API livrées par l'image MS07 `net12` mais non exercées dans Kubernetes |
| T3 PostgreSQL, MinIO, DVC, MLflow, Prefect, Ollama, artefacts | GO partiel | PostgreSQL, MinIO, migrations, MLflow : écrits ; **DVC : Job suspendu, image `net12` non construite** ; **Prefect : embarqué éphémère seulement** ; Ollama : `ExternalName` vers l'hôte ; poids : volumes vides (abstention) |
| T4 Secrets, ConfigMaps, PVC, probes, NetworkPolicy, quotas, non-root | GO | `audit_manifests.py` : 0 problème sur light, full, full-assistant ; aucun Secret dans Git (Secrets générés localement) |
| T5 Terraform et Kustomize, profils, déploiement progressif | GO | `terraform fmt`, `init -lockfile=readonly`, `validate` ; `rollout.py plan` et `apply --stage 0..7 --dry-run` rc=0 |
| T6 Validations et protocole DEP.3B.2 | GO | `kustomize build` 19 / 64 / 66 objets ; `kubectl apply --dry-run=server` réussi sur un cluster kind créé puis détruit par Terraform |
| T7 Secrets locaux et non-régression net12 | GO | voir plus bas |

## Ce qui a changé

- Images actuelles : `vq360-ms07`, `vq360-frontend`, `vq360-ms02` en `net12`.
- Nouveaux : `services/full/ms07-identity.yaml` (autorité TLS, identités), `services/full/ms03-storage.yaml` (MinIO, migrations, publisher à 0 réplique, DVC suspendu), politiques réseau associées, overlay `full-assistant`.
- Quota du profil complet relevé (32 CPU / 12 Gi de limites, 60 pods), identique dans kustomize et Terraform ; variable Terraform `assistant`.
- Outils : `gen_secrets.py --profile full [--dry-run]`, `audit_manifests.py`, `rollout.py` (8 étapes).

## Non-régression (T7)

- `l15c_stack.py check` OK, 24 conteneurs VisionQuality (23 sains + `obs-alert-sink` sans healthcheck par conception), 11 cibles Prometheus sur 11.
- 35 fichiers gelés identiques.
- 150 scores identiques aux références (bottle 42, metal_nut 44, screw 64), comparés image par image.
- Le cluster de test, ses contextes kubectl et le conteneur du nœud sont supprimés ; l'état Terraform et les plans restent ignorés par Git.

## Limites

- Le profil complet n'a jamais tourné : ni démarrage, ni santé, ni JWT entre services dans Kubernetes.
- Le dry-run serveur valide le schéma et l'admission, pas le comportement.
- DVC : image à construire. Prefect : pas de serveur ni de worker. Ollama : l'hôte doit écouter sur une adresse joignable par Docker (décision humaine).
- Un seul nœud ; pas de Kubernetes managé ni de cloud.

## Protocole DEP.3B.2 (à valider, non lancé)

1. Libérer la RAM (minimum 8 Gio libres, sinon étapes 0 à 3 seulement).
2. `terraform apply` du cluster, chargement des images locales dans kind, `gen_secrets.py --profile full`.
3. `rollout.py apply --stage 0`, contrôler les probes et les NetworkPolicies, puis étapes 1 à 6 une à une, avec mesure CPU/RAM/disque à chaque étape.
4. Vérifier : JWT et RBAC entre MS07 et chaque service, identités techniques, publication MS03 (catalogue peuplé par un jeu synthétique autorisé), MLflow, MS02 avec abstention, MS06 si Ollama joignable.
5. Redémarrage de pod, mise à jour progressive et retour arrière sur un service ; arrêt et destruction du cluster.
6. Ne rien déclarer qualifié sans preuve exécutée ; documenter tout échec.
