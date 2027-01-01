# DEP.1 : déploiement portable (état au 2026-12-25)

Rien n'a été poussé, aucune suppression, aucune modification de la pile principale (19 conteneurs sains, 35 fichiers gelés identiques).

## T1 · Dépôt et clones accidentels

| Constat | Détail |
|---|---|
| Racine Git du projet | `<repo>`, branche `feature/l15-visionquality-frontend`, remote `origin` = `https://github.com/niema-n/VisionQuality-AI-360.git` |
| Clone accidentel | un seul : `VisionQuality-AI\VisionQuality-AI-360\` (131 Mo, branche `main` = `338daa04`, base amont d'Anomalib). Aucun commit local propre, aucun remisage, aucune modification suivie ; un fichier non suivi `tatus --short` (543 octets : l'aide de `less` capturée par une redirection mal tapée). Pas de second clone imbriqué ni de dossier de clone incomplet (recherche de `.git` dans le projet et dans le profil) ; `git fsck --connectivity-only` propre |
| Processus | aucun `git clone` actif ; les deux `git.exe` en cours sont des `git log -5 --oneline` de VS Code |
| Dépôt distant (lecture seule, `git ls-remote`) | `main` = `338daa04` (base amont), `develop` = `8004e9e9` ; **la branche de travail et tous les commits NET.1 à NET.6 n'y sont pas** |
| `start.ps1` / `start.sh` | n'existaient pas (d'où `CommandNotFoundException`) : créés par DEP.1 |
| Protection | `.gitignore` : `/VisionQuality-AI-360/` ; le clone n'est pas indexé (aucun gitlink). **Proposition, non exécutée** : le déplacer hors du projet (par exemple vers `<projects>\_tmp\VisionQuality-AI-360-accidental`) puis, avec votre autorisation, le supprimer |

## T2 · Environnement Python local

- Ancien `.venv` : Python 3.13 géré par `uv`, invite `anomalib`, **155 Ko, aucun paquet installé** (`pip list` vide) ; VS Code l'active car il est à la racine de l'espace de travail. Aucun script suivi ne l'utilise (les scripts du dépôt utilisent la bibliothèque standard, les `.venv` des services ou Docker). Conservé tel quel jusqu'à votre autorisation.
- Nouvel environnement `.venv-vq360` (invite `visionquality-ai-360`, Python 3.13) créé par `uv venv`, dépendances locales déclarées dans le `pyproject.toml` racine : `ruff`, `pytest`, `pyyaml` (groupe `dev`) et `playwright` (groupe `browser`), verrouillées avec hachages (`requirements-local.lock.txt`, `requirements-browser.lock.txt`). Aucun PyTorch ni dépendance de conteneur.
- **Blocage** : la stratégie de contrôle d'application de Windows refuse d'exécuter tout `python.exe` fraîchement créé (venv de `uv` ou de `python -m venv`, `poetry.exe`), alors que les anciens environnements restent exécutables. Je n'ai pas cherché à contourner cette stratégie. Conséquence : l'environnement `.venv-vq360` n'est pas activable ici et les dépendances n'y ont pas été installées ; les outils du lanceur sont donc testés avec l'interpréteur de base 3.13 (bibliothèque standard uniquement). Action pour vous : créer l'environnement depuis un contexte autorisé (`python -m venv ...`, voir le README) ou autoriser l'exécutable.
- VS Code : `.vscode/settings.json` suivi (interpréteur `${workspaceFolder}/.venv-vq360`, aucun chemin personnel) et `extensions.json`. Si votre espace de travail a mémorisé l'ancien interpréteur, choisir une fois « Python: Select Interpreter » → `visionquality-ai-360`.

## T3 · venv, Poetry, uv

Stratégie : trois niveaux distincts (services/Docker = `uv` inchangé, environnement local = `venv` ou Poetry depuis une seule déclaration, ancien `.venv` = obsolète). `pyproject.toml` racine = source unique ; `requirements-local.lock.txt` en est dérivé (`uv pip compile`) ; `poetry.lock` s'en dérive aussi mais **n'a pas pu être généré** (Poetry bloqué par la même stratégie). `tools/check_local_locks.py` échoue si les deux verrous divergent : pas de seconde source de vérité. Aucun `uv.lock` supprimé, aucune migration des services. `AGENTS.md` précise la règle. Une migration plus large vers Poetry n'est pas proposée : elle toucherait 7 services dont les versions sont qualifiées pour un gain pédagogique faible ; si elle était exigée, un plan distinct (service par service, preuve des mêmes versions résolues, reconstruction et comparaison des 150 scores) serait nécessaire.

## T4 · Configuration centralisée

Nouveau point d'entrée `start.ps1`/`start.sh` → `deploy/vq360.py`, qui **réutilise** le moteur `docker/net4/net4.py` (désormais paramétré par `VQ360_*`) et les déclarations de `l15c_stack.py` : pas de seconde architecture. Profils `demo` (MS07, MS04+MLflow, MS02, MS01, portail, passerelle) et `full` (+ MS03, MS05, MS06, atelier) ; assistant facultatif ; ports configurables (`.env`), aucun chemin personnel (les montages codés en dur vers `evidence/` ont été paramétrés dans `visionquality-frontend/compose.yaml` et `ms01-inspection/compose.yaml`, valeurs par défaut inchangées pour la pile principale), politiques de redémarrage et contrôles de santé conservés. Préfixe par défaut `vq360app` (les préfixes `vq360-*` existent déjà sur le poste de l'auteur).

## T5 · Initialisation et sécurité

Secrets, clé JWT, autorité TLS locale, identités techniques et comptes générés localement au premier démarrage sous `.vq360/state` (accès réservé à l'utilisateur, jamais affichés ni versionnés) ; migrations MS07/MS03 idempotentes ; ordre MS07 → registre → services → portail → passerelle ; TLS et vérifications JWT inchangés ; `.env.example` sans secret ; volumes de la pile principale jamais réutilisés. Contrôle des secrets avant commit : `tools/security/check_staged.py` (propre) et recherche de motifs sur le diff indexé (seules deux occurrences, un test et une phrase de documentation, ont été corrigées/justifiées).

## T6 · Modèles et jeux de données

`artifacts/manifest.json` : 10 artefacts avec SHA-256, taille, usage et statut de redistribution. Redistribuables : `excluded-sha256.txt` (suivi dans Git, empreintes seulement) et le backbone ResNet-18 (téléchargement public vérifié). **Droits non établis, jamais publiés** : 3 poids PatchCore + manifeste figé, graine MS04 (3 archives, 380 Mo). Qwen3-VL 2B : Apache-2.0, récupéré par Ollama et vérifié par digest. Un artefact absent ou altéré est refusé (`REFUSED`, arrêt code 2) ; `--allow-missing-artifacts` démarre seulement la plateforme et annonce l'inférence indisponible. Aucune simulation n'est présentée comme une inférence ; un catalogue MS03 vide reste « vide ». **Blocage assumé pour DEP.2** : une démonstration réelle depuis un clone vierge exige que le propriétaire livre ces artefacts hors Git et décide leur diffusion.

## T7 · Scripts

`start.ps1`, `stop.ps1`, `start.sh`, `stop.sh` : détection de Python 3.11+, `doctor` (Docker, Compose, mémoire, disque, ports, artefacts), choix du profil, construction, initialisation, démarrage ordonné avec attente des contrôles de santé, résumé des services prêts ou indisponibles, adresse du portail, arrêt sans suppression de volume, relançables. Syntaxe : PowerShell analysé sans erreur ; `bash -n` OK ; **Linux non exécuté**.

## T8 · Tests réellement exécutés

| Test | Résultat |
|---|---|
| `deploy/tests/test_vq360.py` (14 tests) : analyse de `.env`, priorité de l'environnement, profil inconnu refusé, valeurs par défaut sans chemin personnel, artefacts absents/corrompus (taille, SHA-256), import refusé sans copie, manifeste cohérent, Docker absent, démon arrêté, conflit de port, profils, ports propres non signalés, démarrage refusé sans artefacts | 14 réussis |
| `deploy/tests/test_generation.py` (4 tests, Docker Compose requis, chemins avec espaces, préfixe/ports configurés) : aucun montage hors dépôt/état/artefacts, aucun volume ou réseau partagé, aucune image Studio, redémarrage uniquement sur les services permanents | 4 réussis (ils ont trouvé deux montages `evidence/` codés en dur, corrigés) |
| Démarrage réel du profil `demo` par `deploy/vq360.py start` (images préconstruites, artefacts importés, état et ports distincts de la pile principale) | 11 conteneurs sains en 479 s ; `verify_demo.py` 5/5 (refus anonymes, RBAC dont `ml_engineer` refusé sur MS01, inspections Bottle et Metal Nut avec nom/version du registre, Screw `human_review_required`, 16 versions MS04, MS05 honnêtement indisponible) ; MS02 : 150 images, écart de score 0,0 ; Chrome opérateur : 7 écrans |
| Idempotence | second `start` : identifiants de conteneurs identiques, volumes « déjà initialisés », comptes non recréés, 83 s |
| Arrêt et reprise | `stop` : 0 conteneur, 5 volumes conservés ; `start` : 11 conteneurs sains ; 7 inspections avant et après |
| Ressources du profil `demo` | 11 conteneurs, 1 551 MiB ; hôte : 6,8 Go libres avec la pile principale active |
| Non exécuté | Linux/macOS, `poetry lock`, profil `full` par le lanceur, clone vierge, scripts depuis `.venv-vq360` (bloqué), PowerShell `start.ps1` en conditions réelles |

Résidu de test : le répertoire `<temp>\\vq360-dep1` (400 Mo : copie des artefacts et état généré) a été créé par erreur de chemin de ma part (chemin de type MSYS) ; il correspond aux 5 volumes `vq360app-*` arrêtés. À supprimer ensemble avec votre accord.
