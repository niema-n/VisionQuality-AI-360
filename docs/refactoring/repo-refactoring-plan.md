# VisionQuality AI 360 — plan de refactorisation du dépôt hérité d'Anomalib

Statut : **analyse et inventaire seulement. Aucune suppression effectuée.** Les suppressions attendent l'approbation du propriétaire (section 4).

## 1. Sauvegarde vérifiable (faite avant toute action)

Dossier hors dépôt : `<backups>\pre-cleanup-<horodatage>\`

| Élément | Contenu | Contrôle |
|---|---|---|
| `repo-all-refs.bundle` | historique complet, toutes les références (97,6 Mo) | `git bundle verify` OK ; SHA-256 `b73477e0…24a0` |
| `tracked-tree-HEAD.tar` | `git archive HEAD` (41,7 Mo) | SHA-256 `223d5ac4…46f3` |
| `git-lfs-objects/` | copie de `.git/lfs` (57 fichiers) | listés dans `SHA256SUMS.txt` |
| `SHA256SUMS.txt`, `HEAD.txt`, `refs.txt`, `index-listing.txt` | traçabilité | 62 lignes |

Test de restauration : le clone du bundle donne l'arbre `7f76bbe8…`, identique à `HEAD^{tree}`. Les données non suivies par Git (datasets, evidence, volumes, `.venv*`) ne sont **pas** copiées ; elles ne sont pas touchées par ce plan.

## 2. Inventaire des fichiers hérités (référence `338daa04`, dernier commit amont)

Générateur : `tools/repo_inventory.py` (lecture seule). Détail fichier par fichier : `inventory.csv` ; totaux : `inventory_summary.json`.

| Classe | Fichiers |
|---|---|
| Hérités inchangés | 1 773 |
| Hérités modifiés (`.gitignore`, `.pre-commit-config.yaml`, `README.md`, ajouts seulement) | 3 |
| Nos nouveaux fichiers | 511 |
| Hérités supprimés depuis la référence | 0 |
| **Total suivi** | **2 287 fichiers, ≈ 39,35 Mo** |

Mesures « avant » : `.git` 156,5 Mo ; arbre de travail complet 135 239 fichiers ≈ 16,95 Go (dont datasets 10,5 Go, evidence 3,8 Go, `.venv-train` 1,5 Go : non concernés).

Preuve de découplage possible : les 528 fichiers de `src/anomalib` sont **identiques** (aux fins de ligne près) à la roue PyPI `anomalib==2.9.0` ; aucun fichier présent d'un seul côté. Contre 2.9.1, 2 fichiers diffèrent (`dfkde/torch_model.py`, `stats/kde.py`, modèles que nous n'utilisons pas). Nous n'avons modifié ni le moteur ni Studio (`application/`).

## 3. Cartographie des dépendances

Un seul import Python d'Anomalib dans notre code : `services/ms02-computer-vision/benchmark/models.py` (`Padim`, `Patchcore`, `ModelCheckpoint`, `ImageBatch`, `Engine`). Les modèles gelés sont chargés par `ms02_vision/model_store.py` (`DeepCandidate.load`, `load_state_dict(strict=True)` de dictionnaires torch).

Dépendances d'exécution à l'image Studio :
- `services/ms02-computer-vision/Dockerfile` : `FROM anomalib-studio-cpu:baseline` (image construite par `application/docker/Dockerfile`, qui copie `src`, `pyproject.toml`, `uv.lock`, `LICENSE`, `README.md`, `application/backend`, `application/ui`).
- Chemin codé en dur `/app/application/backend/.venv/bin/python` : MS02 Dockerfile et compose, compose du frontend, `deploy/l15c_stack.py` (≈ 4 endroits).
- `ms04` : `benchmark.py` (`IMAGE = "anomalib-studio-cpu:baseline"`), chaînes `compatibility: "anomalib-pytorch-cpu"`.
- `deploy/compose.studio-isolated.yaml` (projet `vq360-l15c-studio`), `dev/*`, `.devcontainer/devcontainer.json`.
- MS01, MS03, MS05, MS06, MS07 et le portail : aucune dépendance au moteur ni à Studio (MS03 est autonome).

Pile mesurée dans l'image : anomalib 2.9.1.dev0 (éditable), torch 2.15.0+cpu, lightning 2.6.6, timm 1.0.31, openvino 2025.4.1, scikit-learn 1.9.1.

## 4. Liste des suppressions proposées (à approuver)

### Phase A — sans risque fonctionnel (≈ 664 fichiers, ≈ 24,05 Mo)

| Groupe | Fichiers | Taille | Justification |
|---|---|---|---|
| `docs/source/` et build de la doc amont | 288 | 22,69 Mo | documentation du projet d'origine (Sphinx), aucune référence depuis nos services |
| tests hérités sans lien avec un composant utilisé | 159 | 0,53 Mo | tests de modèles, données et métriques que nous n'utilisons pas |
| CI/CD et release amont (`.github/`, `.semgrep/`, `.semgrepignore`, `.trufflehogignore`) | 53 | 0,27 Mo | workflows de publication et de release d'Anomalib ; à remplacer par un CI propre au projet si voulu |
| `.agents/skills` spécifiques à Anomalib | 39 | 0,23 Mo | consignes d'assistant du projet d'origine |
| `examples/` (notebooks, scripts) | 101 | 0,16 Mo | **prérequis** : retirer d'abord le montage `examples/` des conteneurs `dev/*` |
| gouvernance amont (CHANGELOG, CONTRIBUTING, CODE_OF_CONDUCT, GOVERNANCE, MAINTAINERS, SECURITY, CITATION.cff) | 7 | 0,15 Mo | métadonnées du projet d'origine ; remplacées par les nôtres (SECURITY et CONTRIBUTING à réécrire, pas seulement supprimer) |
| `tools/` hérités (inference, tiled_ensemble, experimental, benchmark_mebin.py) | 15 | 0,02 Mo | non utilisés |
| packaging amont (MANIFEST.in, tox.ini, `.readthedocs.yaml`, `.markdownlint.yaml`) | 4 | ≈ 0 | outils de publication d'Anomalib |

### Phase B — conditionnelle (≈ 1 048 fichiers, ≈ 11,4 Mo), après preuve de remplacement

`src/anomalib` (528), `application/` (517), `pyproject.toml`/`uv.lock`/`.dockerignore` (3). **Pas de suppression avant d'avoir démontré** :
1. Une image de base de remplacement (python slim + `anomalib==2.9.0` figé + torch 2.15.0+cpu, lightning 2.6.6, timm 1.0.31, openvino 2025.4.1, scikit-learn 1.9.1 + dépendances MS02) qui remplace `anomalib-studio-cpu:baseline`.
2. Les 4 modèles PatchCore gelés se chargent avec la dépendance figée et donnent des scores identiques bit à bit sur les fixtures Gold.
3. Tests MS02 verts, `l15c_stack.py check` ok, test de fumée de la simulation, empreintes des 35 fichiers gelés identiques.
4. Mise à jour des chemins codés en dur (section 3) et de `benchmark.py`. Retrait du projet Compose `vq360-l15c-studio` : décision séparée du propriétaire (ses conteneurs et volumes ne sont pas supprimés ici).

Un adaptateur unique est proposé : `ms02_vision/engine/anomalib_adapter.py`, seul module autorisé à importer `anomalib`.

### À conserver dans tous les cas
`LICENSE` (Apache-2.0), `third-party-programs.txt`, les en-têtes de copyright, `AGENTS.md`, `.gitattributes`, `.gitignore`, `.pre-commit-config.yaml`, les 55 tests des composants utilisés (Patchcore, Padim, extracteur de caractéristiques, moteur, validateurs de données, callbacks, pré/post-traitement, helpers, fixtures) jusqu'à la fin de la Phase B, nos 7 microservices, le portail, les modèles, datasets, volumes, bases de données, preuves, les 35 fichiers gelés et le travail L15C.

## 5. Identité du projet (brouillons, non appliqués)

- `README.md` : remplacer par un README VisionQuality AI 360 (sept microservices, portail, parcours, démarrage), avec une section « Composants tiers » sur Anomalib.
- Nouveau `NOTICE` : Anomalib (Apache-2.0, © Intel Corporation et contributeurs OpenVINO Toolkit) est un composant tiers utilisé, non notre développement. Aucun changement des en-têtes de copyright des fichiers hérités.
- `pyproject.toml` racine : l'auteur « Intel OpenVINO » et la version `2.9.1.dev0` appartiennent au projet d'origine ; ils disparaissent avec la Phase B.
- `.gitignore` et `.pre-commit-config.yaml` : retirer les blocs et exclusions propres à l'amont, en gardant nos règles.

## 6. Structure cible

```
VisionQuality-AI/
├── README.md, NOTICE, LICENSE, third-party-programs.txt, AGENTS.md
├── services/
│   ├── ms01-inspection … ms07-authentication
│   ├── visionquality-frontend/        # portail React, passerelle, déploiement
│   └── vq360-jwt-contract/
├── services/ms02-computer-vision/
│   └── ms02_vision/engine/anomalib_adapter.py   # seul point d'import d'Anomalib
├── docker/ms02-base/                  # image de base propre (anomalib==2.9.0 figé)
├── docs/                              # nos documents (architecture, L15C, refactoring)
├── tools/                             # nos outils
├── datasets/, evidence/, runs/        # données et preuves (hors Git ou LFS)
└── tests/                             # tests de non-régression des composants utilisés
```

## 7. Risques

| Risque | Gravité | Parade |
|---|---|---|
| Rupture de l'image MS02 en retirant `application/` | élevée | Phase B seulement après image de remplacement et preuve bit à bit |
| Chemin `.venv/bin/python` codé en dur | élevée | à remplacer et tester avant suppression |
| Montage `examples/` dans `dev/*` | moyenne | retirer le montage avant la Phase A |
| Perte de fichiers utiles non suivis | faible | sauvegarde vérifiée ; rien de non suivi n'est touché |
| Attribution manquante | moyenne | `LICENSE`, `NOTICE`, copyrights conservés |
| Suppression non retrouvable | faible | historique intact (aucune réécriture) ; bundle de sauvegarde |

## 8. Plan de tests et mesures

Avant et après chaque phase : tests ciblés MS02/MS03, imports, `docker compose config` des piles concernées, `l15c_stack.py check`, empreintes des 35 fichiers gelés, comptage des fichiers suivis et taille (avant : 2 287 fichiers, ≈ 39,35 Mo, `.git` 156,5 Mo). Résultats « après » à ajouter ici après exécution.

## 9. Décisions demandées

1. Approuver la Phase A (avec le retrait préalable du montage `examples/`).
2. Approuver la préparation de la Phase B (image de remplacement et preuves), sans suppression avant votre accord sur ses résultats.
3. Approuver la rédaction du README et de `NOTICE` ci-dessus.
