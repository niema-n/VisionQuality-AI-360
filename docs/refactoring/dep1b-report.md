# DEP.1B — Levée des blocages du déploiement portable

Référence: HEAD `eb07ed1b` (commits DEP.1B: `fa856855`, `0fedcb4d`, `519e1a6a`, `3dc618b2`, `eb07ed1b`, puis le commit de ce rapport).

## Verdicts

| Tâche | Verdict | Résumé |
|---|---|---|
| T1 Nettoyage local | **GO partiel** | Clone accidentel vérifié, mais non déplacé (fichiers tenus par un pager de votre terminal). `vq360-dep1` conservé (voir ci-dessous). |
| T2 Blocage Windows | **GO** (diagnostic) | Cause: Smart App Control. Aucune protection modifiée. |
| T3 Environnement local | **GO** | `.venv-vq360` (Python 3.12.10 signé) validé; ancien `.venv` supprimé. |
| T4 Poetry | **GO** | `poetry lock` exécuté (Poetry 2.5.3), `poetry.lock` généré, cohérence vérifiée. |
| T5 Droits des modèles | **GO partiel** | Stratégie écrite; droits MVTec non confirmés par écrit, donc aucun poids publiable. |
| T6 Scripts et DEP.2 | **GO partiel** | Point d'entrée PowerShell testé; Bash testé sous Git Bash seulement (pas de Linux/WSL utilisateur); clone vierge préparé. |
| T7 Publication | **GO** (plan) | Analyse faite, rien publié ni modifié côté GitHub. |

## T1
- **Clone accidentel** `VisionQuality-AI\VisionQuality-AI-360`: chemin résolu vérifié, HEAD `338daa04` (= `origin/main` amont), 0 commit unique, 0 stash, un seul fichier non suivi (`tatus --short`, sortie d'aide de `less`), aucun modèle, dataset ni secret. Il est ignoré par `.gitignore` (`/VisionQuality-AI-360/`), donc pas d'inclusion accidentelle.
- **Pas déplacé:** `Move-Item` échoue car `git.exe` (pids 10460 et 26584) et `less.exe` (17612), lancés à 15:06 depuis le PowerShell 17804, y ont leur dossier courant (pager de `git log`). Je n'arrête pas vos processus. **Action:** dans ce terminal, appuyer sur `q` puis faire `cd` ailleurs (ou le fermer). Dites-le-moi et je déplace puis supprime le dossier (dossier de transit vide prêt: `Projects\_tmp-delete`).
- Aucun second clone imbriqué ni processus `git clone` actif.
- **`<temp>\\vq360-dep1`** (400 Mo, 81 fichiers): `artifacts/` (copies d'octets, originaux ailleurs), `overrides/`, `verify-demo.json` (déjà copié dans `docs/refactoring/dep1/`) et surtout `state/` (secrets, TLS, secrets de service). Ce `state/` est lié au volume conservé `vq360app-ms07…` (mot de passe et clé de signature de sa base). **Non supprimé:** le supprimer seul rendrait ce volume inutilisable. Il faut une autorisation distincte pour supprimer le dossier et le volume ensemble, ou le déplacer.
- Les 5 volumes `vq360app-*` sont conservés; 0 conteneur `vq360app` actif.

## T2 — cause du blocage Windows
- **Smart App Control** actif (stratégie Code Integrity `{0283ac0f-fff1-49ae-ada1-8a933130cad6}`, état `VerifiedAndReputablePolicyState = 1`, lu sans modification).
- Journal `Microsoft-Windows-CodeIntegrity/Operational`: événements **3077/3033** (blocage d'un binaire non signé ou sans réputation), 179 depuis le 2026-12-02: `.venv-vq360\Scripts\python.exe` 26 fois, `poetry.exe` 10 fois, `_ssl.pyd` des Python gérés par uv, et des fichiers d'autres projets.
- AppLocker: seul l'événement 8001 (stratégie appliquée), aucun blocage.
- Interpréteurs: signés (PSF) `pythoncore-3.11/3.12/3.15` fonctionnent; ceux gérés par uv (3.12, 3.13) ne sont pas signés. Un venv créé depuis le 3.12 signé a un lanceur signé et s'exécute. `ruff.exe` d'Astral est signé.
- Rien n'a été désactivé ni contourné. Deux tentatives de contournement m'ont été refusées et je ne les ai pas répétées.

## T3
- `.venv-vq360` créé depuis `<signed Python 3.12>\\python.exe`, invite `visionquality-ai-360`, installé avec `pip --require-hashes -r requirements-local.lock.txt` (pytest 9.2.0, pyyaml 6.0.4, ruff 0.17.7 et leurs dépendances).
- Tests: `pytest deploy/tests` = 22 passés; `ruff check` propre; `check_local_locks.py` cohérent.
- VS Code: `.vscode/settings.json` suivi, interpréteur `${workspaceFolder}/.venv-vq360`, sans chemin personnel. **Action:** à la première ouverture, choisir l'interpréteur `visionquality-ai-360` si VS Code propose encore l'ancien (il n'existe plus).
- **Ancien `.venv` supprimé** (chemin résolu vérifié, non suivi par Git, 155 Ko sans paquets, `prompt = anomalib`, aucun processus ni script ne l'utilisait: les terminaux concernés étaient fermés). Aucun autre fichier supprimé.

## T4
`poetry check`, `poetry lock`, `poetry install --with dev --sync`, `--with dev,browser`, `poetry check --lock` exécutés avec Poetry 2.5.3 installé par pip dans `.venv-poetry` (git-ignoré, depuis le Python signé). `poetry.exe` reste bloqué par Smart App Control: utiliser `python -m poetry`. Les `uv.lock` des services sont conservés.

## T5
Voir `docs/refactoring/models-and-redistribution.md` (section DEP.1B). Résumé: poids PatchCore et graine MS04 dérivés de MVTec AD (usage commercial interdit, licence exacte non affichée par l'éditeur), backbone ResNet-18 sans licence officielle explicite, graine contenant des images d'exemple MVTec et des chemins locaux. Rien n'est transféré ni publié; le manifeste les marque non redistribuables. Options A à D proposées, au choix du propriétaire.

## T6
- `start.ps1`, `stop.ps1`, `start.sh`, `stop.sh` suivis par Git (les `.sh` exécutables).
- Clone vierge: `<clean-clone>` (chemin avec espaces, HEAD `eb07ed1b`, 701 fichiers, sans `.venv`).
- Testés par `powershell -File .\start.ps1`: `-Doctor` (code 0), `-Doctor -Profile full`, démarrage sans artefacts (arrêt code 2, 0 conteneur créé), profil invalide rejeté, conflit de port (message explicite, code 1), Docker absent du PATH (message explicite, code 1).
- Bash sous Git Bash: `start.sh doctor` code 0, `start.sh` sans artefacts code 2, `stop.sh` code 0 (volumes conservés). `bash -n` OK.
- **Linux non validé:** `wsl -l` ne montre que `docker-desktop` (distribution interne). Rien installé.
- Profil full non démarré (RAM libre ~8 Go, il en demande 6 et télécharge le backbone): réservé à DEP.2.

## T7 — publication GitHub (aucune action distante)
- **Remotes:** `origin` = https://github.com/niema-n/VisionQuality-AI-360.git (contient seulement `main` = `338daa04`, base amont, et `develop` = `8004e9e9`); `upstream` = Anomalib, push désactivé.
- **Aucun travail unique distant:** `origin/develop` est ancêtre de la branche locale `develop` (qui a 1 commit de plus). Rien sur GitHub n'est absent du local, donc le remplacer ne perd rien.
- **Historique à publier:** 1 345 commits atteignables, dont 104 à vous (auteur unique, e-mail personnel dans les métadonnées) et le reste issu d'Anomalib (Apache-2.0).
- **Scan de secrets** (`tools/security/scan_history.py --branches --not 338daa04`, commit par commit, 1 243 commits, 6 min 40): 16 alertes, **toutes dans des commits amont publics** (aucun commit à vous): mot de passe public `guest` de l'URL FTP MVTec dans des fichiers d'Anomalib, et `${GITHUB_MCP_SERVER_TOKEN}` (référence de variable) dans des workflows `.lock.yml`. Ce sont des faux positifs; aucun secret réel.
- **Fichiers lourds:** aucun blob de plus de 5 Mo dans les commits à vous; pack de 92,6 Mo; 4 notebooks sous Git LFS (`evidence/ms02-l15c/colab_*.ipynb`).
- **Chemins personnels:** aucun chemin utilisateur local dans les fichiers de code suivis (les chemins des rapports ont été remplacés par des repères `<repo>`, `<backups>`, `<clean-clone>`, `<temp>`).
- Plan: voir `docs/refactoring/github-publication-plan.md`.

## Actions pour vous
1. Terminal PowerShell 17804: `q`, puis `cd` ailleurs (ou fermer) pour libérer le clone accidentel.
2. Décider du sort de `vq360-dep1` (+ volume ms07) ou de son déplacement.
3. Choisir la voie pour les poids (A à D) et l'éventuelle demande écrite à MVTec.
4. Valider le plan de publication; décider quoi faire de l'e-mail dans les métadonnées Git.
5. Pour valider Linux: autoriser une distribution WSL ou fournir une machine Linux.

## Blocages avant DEP.2
Poids non redistribuables (la démonstration d'inférence dépend de votre livraison hors Git), Linux non testé, clone accidentel non encore retiré. Attente de votre approbation avant DEP.2.
