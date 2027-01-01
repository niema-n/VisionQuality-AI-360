# Protocole DEP.2 : validation depuis un clone vierge

À exécuter **seulement après** l'approbation de DEP.1 et la publication explicite de la branche par le propriétaire. DEP.1 ne publie rien.

## 0. Conditions

- Dossier de test **hors du projet principal**, par exemple `C:\Users\<vous>\VQ360-clean-test` (jamais dans le dossier du projet principal).
- Idéalement une seconde machine ou une VM ; à défaut, un utilisateur Windows distinct ou WSL2 pour Linux. Aucun ancien `.venv`, aucun volume `vq360-l15*` ni `vq360-net4-*` n'est utilisé ; le préfixe par défaut est `vq360app`.
- Les artefacts privés (modèles, graine MS04) sont fournis dans un dossier séparé avec leurs empreintes de `artifacts/manifest.json`.
- Ne pas arrêter la pile principale ni les autres projets. Vérifier d'abord `python deploy/vq360.py doctor` (mémoire, ports).

## 1. Clone et contrôle du dépôt

```
git clone <url du dépôt publié> VQ360-clean-test
cd VQ360-clean-test && git log --oneline -1 && git status --short   # propre
git ls-files | grep -E "(^|/)(\.env|.*\.pem|.*-password)$"          # doit être vide
python tools/check_local_locks.py
python -m unittest discover -s deploy/tests -p "test_vq360.py"
```

## 2. Scénarios

| # | Scénario | Commande | Résultat attendu |
|---|---|---|---|
| A | Docker arrêté | `start` | message « The Docker daemon does not answer », aucun conteneur |
| B | Artefacts absents | `start` | arrêt code 2 avec la liste des fichiers manquants |
| C | Artefact corrompu | `artifacts import` d'un dossier contenant un modèle altéré | `REFUSED`, rien de copié |
| D | Plateforme seule | `start --allow-missing-artifacts` | authentification, portail, passerelle sains ; MS02/MS04/MLflow non démarrés et annoncés indisponibles |
| E | Profil demo réel | `artifacts import` puis `start` | MS07, MLflow, registre MS04, MS02, MS01, portail, passerelle sains ; temps de première construction relevé |
| F | Vérification | `python docker/net4/net4.py run deploy/verify_demo.py` avec les mêmes variables `VQ360_*` | 5 parcours réussis (refus anonymes, RBAC, inspections Bottle et Metal Nut avec provenance du registre, Screw en revue humaine, registre à 16 versions) |
| G | Idempotence | relancer `start` | aucun conteneur recréé inutilement, données et comptes intacts |
| H | Arrêt et reprise | `stop` puis `start` | volumes conservés, mêmes comptes et mêmes inspections |
| I | Conflit de ports | occuper le port du portail puis `doctor` | erreur explicite avec la variable à changer |
| J | Profil full | `start --profile full` (≥ 6 Go libres) | tous les services sains, sauf MS06 sans Ollama (signalé non prêt) |
| K | Assistant | `ollama` puis `start --with-assistant` | digest vérifié, consultation MS04/MS01 avec citations |
| L | Navigateur | importer la CA, ouvrir le portail, parcours opérateur et administrateur | connexion, inspection, historique |

## 3. Mesures à relever

Durée de la première construction, durée d'un redémarrage, mémoire des conteneurs (`docker stats`), espace disque des images, versions de Docker/Python/OS.

## 4. Critères de réussite

Scénarios A à I réussis sous Windows ; les mêmes sous Linux pour valider `start.sh` ; aucun secret dans `git status` ; aucune écriture hors du dossier de test, de `.vq360/` et des volumes `vq360app-*` ; pile principale inchangée.

## 5. Ce que DEP.2 ne fait pas

Pas d'entraînement, pas de publication des poids, pas de modification des seuils, pas de migration vers Poetry.

## 6. Préparation DEP.1B

- Clone vierge local prêt: `<clean-clone>` (HEAD `eb07ed1b`, sans `.venv`, chemin avec espaces). À mettre à jour (`git pull` local) si de nouveaux commits sont ajoutés avant DEP.2.
- Déjà vérifié depuis ce clone: `-Doctor`, refus sans artefacts (code 2), profil invalide, conflit de port, Docker absent; `start.sh`/`stop.sh` sous Git Bash.
- Le profil `full` télécharge le backbone ResNet-18 (46 Mo, download.pytorch.org) et demande ≥ 6 Go de RAM libre.
- Les artefacts non redistribuables sont à fournir hors Git (`artifacts import <dossier>`).
- Linux réel: non validé tant qu'aucune machine ou distribution n'est autorisée.

## 7. Résultat DEP.2 (Windows, demo)
Exécuté le 2026-12-25 depuis le clone vierge local: voir `docs/refactoring/dep2-report.md`. Restent à faire: profil full (≥ 6 Go libres), Linux réel, requalification des latences sur machine au repos, clone depuis le futur dépôt privé.
