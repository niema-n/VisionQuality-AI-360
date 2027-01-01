# DEP.3B.2B — Clôture Kubernetes

Cluster kind jetable (Terraform, `-var profile=full`), profil `full-orchestration` (profil complet + assistant + Prefect), images locales chargées une à une.
Conditions : seuil exceptionnel de 5 Gio pour cette phase (décision du propriétaire, 8 Gio rétabli ensuite), suspension sous 3 Gio, arrêt sous 2 Gio.
net12 arrêtée après une sauvegarde vérifiée (`VisionQuality-Backups/pre-dep3b2b-20261230`, `ok: true`), puis restaurée. Preuves : `docs/refactoring/dep3b2b/`.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Silver/Gold synthetic-disc et DVC | GO | PVC `ms03-data` (datasets 71, rapports 6, Silver 7, Gold 9, configuration 5 fichiers, listes SHA-256 identiques) ; Pod DVC : 87 fichiers suivis, 88 objets poussés vers un dépôt local, copie de travail et cache supprimés, `dvc pull`, empreinte globale identique (`dvc.txt`) |
| T2 Publisher et premier transfert HTTPS | GO | `qualify_publication.py` : 11/11 (`publication.json`) ; catalogue vide avant ; premier transfert 85 références, 83 objets envoyés ; second appel : même opération, 0 envoi ; Gold avec parent Silver ; viewer 403, sans jeton 401, mauvaise audience 401, jeton falsifié 401 ; TLS strict ; persistance après redémarrage de PostgreSQL et MinIO |
| T3 Prefect | GO | serveur et worker transposés (`overlays/full-orchestration`) ; cycle MS05 réel (`POST /v1/runs` 202 → `succeeded`), flow run Prefect `COMPLETED` ; historique conservé après suppression du pod serveur (PVC `prefect-home`) ; accès anonyme 401. Le cycle n'avait aucune donnée à traiter (`fetched: 0`) : il prouve l'orchestration, pas une analyse |
| T4 MS06, Qwen3-VL, Tool Calling | GO partiel | conversation 201, appel d'outil MS04 réel (source `models`, 12 éléments, statut `evidence`) avec jetons délégués, refus d'une demande hors périmètre (`abstention`), 401 sans jeton ; Ollama de l'hôte inchangé, sortie limitée à `192.168.65.254/32:11434`. **Pas de consultation MS01 démontrée**, pas de TLS interne au profil (voir limites) |
| T5 Portail via la passerelle Kubernetes | **NON FAIT** | il n'existe pas de passerelle nginx dans les manifestes Kubernetes ; le portail n'a pas été testé dans cette phase (testé en DEP.3B.2 via `port-forward`) |
| T6 Initialisation des artefacts et de MS04 | GO | `deploy/k8s/scripts/load_artifacts.py` : PVC `ms02-models`, `ms02-detector`, `ms03-data`, `ms04-governance`, `mlflow-tracking`, `mlflow-artifacts` ; sources locales ou volumes Docker en lecture seule, listes SHA-256 comparées fichier par fichier ; poids gelés comparés au manifeste ; MS04 prêt après chargement |
| T7 Preuves, destruction, restauration | GO | cluster détruit par `terraform destroy` ; `l15c_stack.py up` ; `check` OK ; 24 conteneurs (23 sains + `obs-alert-sink`) ; 11 cibles sur 11 ; 35 fichiers gelés identiques ; 150 scores identiques (42, 44, 64) |
| T8 Documentation | GO | ce rapport, `docs/kubernetes.md`, matrice pédagogique |

RAM libre mesurée toutes les 2 s : 3,41 Gio au minimum, 6,04 au maximum, 61 min, aucun échantillon en suspension ni en arrêt.

## Défauts trouvés et corrigés

1. Publisher 503 : les racines de données (datasets, rapports, Silver, Gold) n'étaient pas montées, et l'image `net11` embarque une configuration sans `synthetic-disc` (la pile Docker monte la configuration suivie). Les deux sont maintenant lues depuis le PVC `ms03-data` en lecture seule.
2. Quota de PVC (12) dépassé par le profil complet : relevé à 20 dans l'overlay `full`.
3. Les pods chargeurs doivent attendre que les PVC existent (créés à l'étape de leur service).

## Limites

- **Portail via passerelle** : non qualifié ; il faudrait un nginx TLS dans le cluster (étiquette `tier: edge`) avec la liste blanche de la passerelle Docker.
- Le certificat du publisher n'est valide que pour `localhost` (génération partagée avec la pile Docker) : le client passe par `kubectl port-forward`. Un nom de service demanderait de régénérer la CA de session.
- Le cycle Prefect ne traite aucune inspection : aucune analyse métier n'est démontrée.
- Les volumes du cluster sont perdus à la destruction ; un seul nœud ; pas de Kubernetes managé ni de cloud.
- Les poids sont copiés localement, jamais redistribués.
