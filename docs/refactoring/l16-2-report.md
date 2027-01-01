# L16.2 — CI/CD GitHub Actions

Date : 2026-12-29. Aucun push, aucune exécution sur GitHub, aucun entraînement, aucune promotion ; L16.3 non commencée. La pile principale (`:net11`, 24 conteneurs) n'a pas été modifiée.

**Le point essentiel : les workflows sont écrits et validés localement, mais ils n'ont jamais tourné sur GitHub.** La première exécution réelle reste à faire et peut révéler des écarts (durées, espace disque, cache, comportement des actions). Détail dans `docs/ci-cd.md`.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Inventaire, étiquettes de sauvegarde | **GO** | aucun workflow n'existait ; commandes de test inventoriées par service ; `backup_main.py` crée désormais des étiquettes immuables `pre-<dossier de sauvegarde>` (plus de déplacement de `:pre-net5`) ; 11 alias immuables `:pre-l16-1b-20261229` créés pour les images de la phase précédente, rien supprimé |
| T2 Workflows CI backend/frontend | **GO partiel** | `ci.yml` (Ruff, mypy, verrous, pytest d'outillage, matrice de 8 services, Pandera/L15ter, portail, déploiement) ; chaque commande a été exécutée localement, sauf les actions GitHub elles-mêmes. Limites : 10 tests MS07 qui exigent PostgreSQL sont ignorés ; mypy ne couvre que le code d'observabilité et de CI |
| T3 Build Docker et smoke | **GO partiel** | `docker-smoke.yml` (images légères, profil demo sans artefacts de modèles, portail HTTPS, `/metrics` fermé) et `ci-heavy.yml` (MS02) ; syntaxe et politique validées ; **chaîne smoke non rejouée localement** (elle exigerait une seconde pile complète) |
| T4 Secrets, vulnérabilités, SBOM, épinglage | **GO partiel** | gitleaks (image épinglée par digest) sur l'arbre suivi : 0 résultat ; garde `check_staged.py --tracked` OK ; actions épinglées par SHA (vérifiés contre les étiquettes officielles) ; permissions minimales vérifiées par `check_workflows.py` ; **Trivy et SBOM non exécutés localement** (image non présente, réseau lent) : le workflow ne bloque pas (`exit-code: 0`) |
| T5 Livraison manuelle | **GO** | `release-manual.yml` : `workflow_dispatch` uniquement, artefact de workflow, aucune publication ; vérifié par le contrôleur de politique (aucune commande de publication ou de déploiement) |
| T6 Validation locale | **GO** | actionlint (image épinglée) : 0 avertissement sur les 5 workflows ; `check_workflows.py` : OK ; 9 tests du contrôleur ; Ruff sur tout le dépôt : propre (3 erreurs préexistantes corrigées) |
| T7 net11, 150 scores, fichiers gelés, cibles | **GO** | 24 conteneurs (19 métier sains + 5 d'observabilité, le récepteur local sans contrôle de santé), `check` : 27 services OK ; 150 scores **identiques** à la référence ; 35 fichiers gelés identiques ; 11 cibles Prometheus sur 11 `up` |
| T8 Documentation et commit | **GO** | ce rapport, `docs/ci-cd.md`, matrice (ligne 9), README |

## Résultats des commandes exécutées localement (mêmes commandes que le CI)

| Commande | Résultat |
|---|---|
| `ruff check .` | propre |
| mypy 2.5.0 (`tools/ci/mypy.ini`, 7 fichiers, rejoué après les dernières modifications) | aucun problème |
| `tools/check_local_locks.py` | cohérent |
| `pytest deploy/tests tools/security/tests tools/ci/tests` | **163 réussis** après correction de 2 échecs (voir « Corrections ») |
| `service_tests.py library` | 60 réussis |
| `service_tests.py ms01` / `ms03` / `ms04` / `ms04-tracking` / `ms05` / `ms06` / `ms07` | 15 / 162 / 6 / 13 / OK / 33 / 31 (10 ignorés) |
| MS02 (arbre suivi exporté, image `vq360-ms02:net11`) | 319 réussis, 4 ignorés |
| Pandera et pipeline L15ter (`ml/l15ter/tests`) | 22 réussis |
| Portail (typecheck, 39 tests, `vite build`) | OK (image Node épinglée par digest) |
| `deployment_checks.py` (promtool, amtool, contrat, tableaux, Compose) | OK |

## Corrections trouvées pendant la qualification

- **Régression de L16.1B dans les tests de déploiement** : l'option `--with-observability` du lanceur n'existait pas dans l'objet d'arguments d'un test (`test_start_without_artifacts…`), et le test de génération refusait les montages en lecture seule de cAdvisor (`/var/lib/docker`, `/sys`…). Le test accepte désormais uniquement ces chemins système, pour le service `cadvisor`, et à condition qu'ils soient en lecture seule.
- **Trois erreurs Ruff préexistantes** (variable inutilisée dans `e2a_candidate.py`, deux lignes trop longues) : corrigées sans modifier le comportement, car `ruff check .` aurait fait échouer le CI.
- **Tests de services** : dossier `tools` de MS03 monté en lecture seule (hors image), tests de MS04 répartis entre l'image du registre et l'image de tracking, `deploy/` de MS06 et racine du dépôt pour MS02 et le suivi MS04 montés en lecture seule. Rien n'a été exclu pour masquer un échec.
- **Faux positif du contrôleur de politique** (texte `no:cacheprovider` pris pour une image Docker) : analyse remplacée par une lecture de l'opérande de `docker run`, avec un test.

## Réserves

- **Aucune exécution GitHub réelle** : à faire après publication (hors périmètre ; aucun push).
- **Trivy / SBOM** non validés localement ; leurs seuils seront décidés après la première exécution.
- **Construction locale lente** : des téléchargements de dépendances ont pris plus de 25 minutes sur ce poste (réseau), ce qui a fait échouer une première construction (délai de téléchargement) ; les temps réels sur GitHub sont inconnus.
- **mypy** n'est pas dans le jeu d'outils verrouillé par hachage (versions épinglées seulement).
- Les images de rollback `pre-net5` ne sont plus déplacées : l'étiquette existante reste telle quelle.
- Le typage de `vq360_jwt_contract/__init__.py` (erreurs préexistantes) n'est pas bloquant.
