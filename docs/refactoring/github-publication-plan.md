# Plan de publication vers un nouveau dépôt privé (non exécuté)

Aucune action GitHub n'a été faite: pas de création, pas de suppression, pas de changement de remote, pas de push.

## Constats
- `origin` actuel: `niema-n/VisionQuality-AI-360` avec `main` (`338daa04`, base amont) et `develop` (`8004e9e9`), sans travail NET/DEP/L15C. Tout son contenu est dans l'historique local.
- 1 345 commits atteignables (104 à vous, le reste Anomalib sous Apache-2.0). L'attribution reste dans l'historique, `LICENSE`, `NOTICE` et `third-party-programs.txt`.
- Scan commit par commit: 16 alertes, toutes dans des commits amont publics, aucun secret réel. Aucun blob > 5 Mo dans vos commits. 4 notebooks en LFS.
- Les métadonnées de vos 104 commits portent votre e-mail personnel; une réécriture d'historique est exclue sans votre accord.

## Étapes proposées (chacune après votre accord)
1. Créer un dépôt **privé** neuf (autre nom ou après renommage/archivage de l'ancien; la suppression de l'ancien n'est pas nécessaire et reste à votre décision).
2. Vérifier avant push: `git status` propre, `tools/security/check_staged.py`, `git lfs ls-files` (les 4 notebooks LFS exigent un LFS actif côté dépôt), taille du pack (~93 Mo).
3. Ajouter le nouveau dépôt comme remote **supplémentaire** (ex. `delivery`), sans toucher à `origin` ni `upstream`.
4. Pousser seulement les branches voulues (au minimum `feature/l15-visionquality-frontend` et `main` ou `develop`), jamais `--mirror`, jamais de force.
5. Après revue, rendre le dépôt visible au professeur (collaborateur), puis exécuter DEP.2 depuis un clone vierge.
6. Ne pousser ni poids, ni datasets, ni `.vq360/`, ni secrets (déjà ignorés).

## Décisions à prendre
Nom du dépôt; conserver ou archiver l'ancien; branche par défaut; conserver ou non l'e-mail dans l'historique; avec ou sans les branches `feature/*`.
