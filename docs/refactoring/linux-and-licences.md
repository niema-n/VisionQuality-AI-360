# Qualification Linux (WSL) et droits MVTec

## Linux: état et procédure
- **État mesuré:** `wsl -l -v` ne liste que `docker-desktop` (distribution interne de Docker, non utilisable comme poste de test). Git Bash n'est pas Linux et ne vaut pas validation.
- **Installation officielle (à faire par vous, privilèges administrateur):** dans un PowerShell **administrateur**: `wsl --install -d Ubuntu`, redémarrer si demandé, créer l'utilisateur Ubuntu. Activer l'intégration WSL de Docker Desktop pour Ubuntu (Settings > Resources > WSL integration).
- **Ensuite (moi):** `wsl -d Ubuntu`, `git clone` du dépôt local depuis `/mnt/c/...` vers `~/vq360-clean` (système de fichiers Linux), `bash start.sh doctor`, `bash start.sh --profile demo`, `bash stop.sh`, résultats consignés séparément de Windows.
- **Limites à annoncer même après ce test:** WSL2 partage le noyau et Docker Desktop de la machine; ce n'est pas un Linux natif sans Docker Desktop.
- **Statut:** non réalisé, en attente de votre intervention.

## Droits MVTec
- **Vérifié le 2026-12-25 sur la page officielle MVTec AD:** licence CC BY-NC-SA 4.0 (usage commercial interdit); en cas de doute sur la clause non commerciale, il faut contacter MVTec. Le texte de la page ne publie pas d'adresse e-mail dédiée: le canal officiel est le formulaire https://www.mvtec.com/contact.
- Le brouillon de demande est dans `docs/refactoring/mvtec-permission-request.md`. Il n'est pas envoyé.
- Aucun poids ni dataset n'est transmis; la livraison reste « plateforme seule » ou « artefacts importés par le propriétaire ».

## Mise à jour DEP.2B
Ubuntu 24.04 WSL2 installé; clone natif testé (doctor, garde-fous). Docker Desktop n'est pas intégré à cette distribution: voir `dep2b-report.md` (T5).
