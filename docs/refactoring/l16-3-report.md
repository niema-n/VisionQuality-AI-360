# L16.3 — Kubernetes, kind et Terraform

Date : 2026-12-30. Aucun push, aucun entraînement, aucune promotion, aucun cloud ; L16.5 non commencée. La pile Docker principale (`:net11`, 24 conteneurs) n'a pas été arrêtée ni modifiée. Détail technique, commandes et limites : `docs/kubernetes.md`.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Ressources, outils, cluster isolé | **GO** | kind 0.33.0 et Terraform 1.17.3 installés dans `.tools/` (ignoré par Git), SHA-256 vérifiés ; kubectl 1.36.1 de Docker Desktop ; nœud `kindest/node:v1.37.0` épinglé par digest ; cluster `vq360` sans port publié. RAM libre de l'hôte : 3,9 Gio avant, 4,7 Gio avec le cluster actif. net11 inchangé |
| T2 Manifests des 7 microservices, profils léger et complet | **GO partiel** | profil léger complet et qualifié ; profil complet (MS01 à MS06) écrit et validé par `kubectl apply --dry-run=server` (42 objets), **jamais démarré** ; MS03 incomplet (sans MinIO, DVC, identité de publication), pas de Prefect ni d'Ollama |
| T3 Services, ConfigMaps, Secrets, PVC, sondes, limites, isolation | **GO** | Pod Security `restricted` appliquée, utilisateurs non root, système de fichiers en lecture seule, ressources limitées, sondes de démarrage/disponibilité/vivacité, PVC, Secret `ms07-secrets` généré sans jamais afficher de valeur ; NetworkPolicies : une connexion interdite échoue réellement (kindnet les applique) |
| T4 Modules Terraform, fournisseurs verrouillés, plan/apply/destroy | **GO** | modules `kind-cluster` et `platform-namespace`, fournisseurs `tehcyx/kind` 0.13.0 et `hashicorp/kubernetes` 3.6.0 en versions exactes, `.terraform.lock.hcl` pour 3 plateformes ; `plan` (4 à ajouter), `apply` (4 créés), `destroy` (4 détruits, le conteneur du nœud a disparu). État local ignoré par Git |
| T5 Qualification du profil léger | **GO** | `qualify.py --reset` : **12 contrôles sur 12** (voir ci-dessous) |
| T6 Ressources | **GO** | nœud kind 1,5 Gio de mémoire, ~60 % d'un cœur au pic de démarrage ; pods applicatifs ~100 Mo au total ; disque : image du nœud 1,34 Go (388 Mo compressés). **Profil complet non lancé** : environ 6 à 8 Gio supplémentaires seraient nécessaires pour 3,9 à 4,7 Gio de RAM libre, avec la pile principale active |
| T7 net11, 150 scores, fichiers gelés, cibles | **GO** | `check` OK, 24 conteneurs en marche (le récepteur d'alertes n'a pas de contrôle de santé), **150 scores par image identiques** (seules les latences diffèrent, +50 à 100 % pendant que le cluster tournait : mesure faite sous charge, non comparable), 35 fichiers gelés identiques, 11 cibles Prometheus sur 11 `up` |
| T8 Documentation et commit | **GO** | `docs/kubernetes.md`, `deploy/k8s/README.md`, ce rapport, matrice (ligne 13 passée à « Partiel »), README |

## Qualification du profil léger (`docs/refactoring/l16-3/qualification.json`)

| Contrôle | Résultat |
|---|---|
| Pods prêts, Job de migration terminé | OK |
| Comptes créés (administrateur, opérateur) avec des mots de passe aléatoires de la durée du test | OK, valeurs non affichées |
| Connexion JWT par le nom DNS `ms07-auth` | OK |
| JWKS servi (RS256) | OK |
| RBAC : sans jeton 401, opérateur 403, administrateur 200 | OK |
| NetworkPolicy : un pod non étiqueté ne joint ni l'API ni le portail ; le client étiqueté joint l'API | OK |
| NetworkPolicy : le client ne joint pas PostgreSQL directement | OK |
| Persistance : l'administrateur se connecte encore après la suppression du pod PostgreSQL (même PVC) | OK |
| Redémarrage du pod API : un jeton émis avant est encore accepté (clé de signature stable dans le Secret) | OK |
| Mise à jour progressive : aucun contrôle de disponibilité en échec (3 contrôles), révision 5 → 6 | OK |
| Retour arrière à la révision précédente | OK |

La première exécution a donné 8 contrôles sur 12 : le client de test n'avait pas de règle de sortie (refus par défaut) ; la règle a été ajoutée et la qualification relancée entièrement depuis une base neuve.

## Problèmes rencontrés et traités

- **Plages d'adresses Docker épuisées** : `kind` et Terraform ne pouvaient pas créer leur réseau ; le réseau `kind` a été créé à la main avec le sous-réseau `10.238.60.0/24` (il reste en place après `destroy`).
- **`kind load docker-image`** échoue avec le magasin containerd de Docker ; import par `docker save | ctr images import`.
- **MS07** refuse un émetteur non HTTPS hors boucle locale : émetteur `http://127.0.0.1:9234` comme dans la pile Docker (identifiant, pas une adresse réseau).
- **MS01** exige un fichier d'exclusion non vide, puis la CA de l'autorité MS07 et des jetons d'identités techniques : il a été retiré du profil léger et placé dans le profil complet, **non qualifié**.
- La commande qui échouait le plus longtemps était le téléchargement de l'image du nœud (1,3 Go) ; aucune autre ressource externe n'a été téléchargée hors des deux binaires et des deux fournisseurs Terraform.

## Réserves

- Le JWT n'est validé de bout en bout que par MS07 ; la validation par un second service dans Kubernetes reste à faire (identités techniques et autorité TLS à traduire).
- Le profil complet n'est ni démarré ni qualifié : ce ne sont que des manifests acceptés par le serveur d'API.
- Un seul nœud, une seule réplique par service : pas de haute disponibilité démontrée.
- La signature GPG de Terraform n'a pas été vérifiée, seulement son SHA-256 (comparé au fichier de sommes publié).
- Les Secrets Kubernetes ne sont pas chiffrés au repos dans etcd (kind).
- Les contrôles Terraform et kustomize ne font pas encore partie du CI GitHub Actions (L16.2).
