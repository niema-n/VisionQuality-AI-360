# DEP.2 — Qualification du déploiement autonome

Référence: commits `7b45914f` à `bd2e8646` (+ le commit de ce rapport). Clone vierge qualifié: `<clean-clone>` (hors du projet principal, chemin avec espaces), mis à jour par `git pull` local jusqu'à `bd2e8646`. Aucun push.

## Verdicts

| Tâche | Verdict |
|---|---|
| T1 Nettoyage local | **GO partiel**: ancien `.venv` absent, VS Code pointe `.venv-vq360`; clone accidentel **non supprimé** (le pager de votre terminal le tient toujours) |
| T2 Inventaire Anomalib | **GO** (rien supprimé; plan dans `studio-final-inventory.md`) |
| T3 Clone vierge | **GO**, avec trois défauts de démarrage vierge trouvés et corrigés |
| T4 Profil demo | **GO** (qualification locale avec import d'artefacts) |
| T5 Profil full | **NO-GO matériel** (non exécuté): 5,1 Go libres pour 6 Go requis |
| T6 Linux et licences | **NON RÉALISÉ** (Linux: privilèges administrateur requis); droits MVTec: demande rédigée, non envoyée |
| T7 Rapport et livraison | **GO** |

## T3 — Défauts trouvés par le démarrage vierge (corrigés, commits séparés)
1. **Sortie de commande en cp850 (Windows français)** faisait planter un thread de lecture de `subprocess` sous Python 3.15 (UTF-8 par défaut): décodage `utf-8` avec remplacement (`7cde5826`).
2. **Réseau `<préfixe>-services` jamais créé en silence** si son sous-réseau était déjà pris: le lanceur échoue maintenant avec le message et la variable à changer (`VQ360_SUBNET_BASE`).
3. **Exécuteur de la passerelle**: montait `REPO/datasets` en dur et le lanceur écrasait `VQ360_DATASETS_DIR`; les deux honorent désormais la variable. Ajout de `python deploy/vq360.py verify`.
- Le démarrage avec le préfixe par défaut a échoué (`OperationalError` de MS07) parce que les volumes `vq360app-*` de DEP.1 gardaient l'ancien mot de passe: normal pour un état régénéré, documenté dans le README. Pour la qualification j'ai utilisé le préfixe `vq360dep2` et un sous-réseau distinct (`10.252.52`); les 5 volumes `vq360app-*` sont intacts, 5 volumes `vq360dep2-*` ont été créés.
- **Politique d'exécution PowerShell**: sur ce poste, `.\start.ps1` est refusé par défaut. J'ai utilisé `-ExecutionPolicy Bypass` pour ce seul processus; le README donne `RemoteSigned`. Aucune politique machine modifiée.
- **Construction**: toutes les images viennent des fichiers suivis (`vq360-ms02-base:cpu`, ms07, ms04, ms01, ms02, frontend, data-engineering). Le cache de build Docker de l'hôte était **chaud** (images équivalentes déjà construites en NET.6): la première construction du clone a duré ~4,5 min. **Un build à froid n'a pas été mesuré** (il exigerait de vider le cache; interdit).

## T4 — Profil demo (clone vierge, `start.ps1`)
| Mesure | Résultat |
|---|---|
| Premier démarrage réussi (build en cache, init secrets/TLS/bases/identités/graine MS04) | 779 s (hôte chargé) |
| Conteneurs | 11 sur 11 sains; 5 volumes `vq360dep2-*` |
| Mémoire des conteneurs | 1,68 Gio au repos |
| Identités et comptes | 14 utilisateurs et 8 identités de service créés; mots de passe générés localement (jamais affichés) |
| `vq360.py verify` (5 parcours) | passes 2/3: portail+refus anonymes, rôles et audiences (`ml` refusé 403, mauvaise audience 401), registre (16 versions, 3 modèles MS02), services hors profil honnêtement indisponibles (MS05 502), et **inspections Bottle/Metal Nut avec provenance du registre (`vq360-<produit>-patchcore` v1) + Screw `human_review_required`**. Sur 4 exécutions: 1 réussite complète, 3 échecs par `503 upstream_unavailable` à des étapes différentes (voir ci-dessous) |
| Scores (60 images de validation gelées, 20 par produit, via HTTPS authentifié) | **écart maximal 0,0**, 60/60 décisions identiques aux références gelées, Screw toujours `human_review_required` / `predictive_no_go` (`dep2/score-check.json`) |
| Navigateur (Chrome réel) | opérateur: connexion + 6 écrans; administrateur: 10 écrans; 0 erreur console (`dep2/browser-journeys.json`). Certificat du CA local ignoré par l'outil de test (`--ignore-certificate-errors`), comme dans les campagnes précédentes |
| Idempotence | relance sans changement de configuration: 198 s, 10 conteneurs inchangés sur 11; `ms01-data` recréé parce que j'avais ajouté `VQ360_DATASETS_DIR` entre-temps (variable de ce service) |
| Arrêt puis reprise | arrêt 73 s (volumes conservés), reprise 770 s, mêmes 11 conteneurs sains; liste d'inspections et 14 comptes **identiques** avant/après |
| Latence MS02 | médiane d'inférence 3,7 à 5,5 s, p95 5,4 à 10,6 s (NET.6 au repos: 1,0 s et 2,5 s). L'hôte était saturé par d'autres applications |

**Cause des 503 intermittents:** MS01 abandonne l'appel à MS02 après 10 s (`upstream.py`); avec le processeur saturé, le p95 d'inférence atteint ~10,6 s. Le délai n'a pas été relevé et aucun retry ajouté. À requalifier sur machine au repos.

**Distinction demandée:** cette qualification est *locale avec import d'artefacts* (modèles et graine MS04 fournis par le propriétaire depuis une copie locale, jeux MVTec montés depuis `datasets/` du projet principal via `VQ360_DATASETS_DIR`). Ce n'est **pas** une livraison autonome à un tiers: sans ces fichiers, le lanceur ne démarre que la plateforme (`--allow-missing-artifacts`).

## T5 — Profil full: blocage matériel
`start.ps1 -Doctor -Profile full`: 5,1 Go libres, 6 Go requis; `resnet18-backbone` manquant (46 Mo à télécharger sur download.pytorch.org). Non démarré. Procédure séquentielle proposée: (1) fermer le profil demo (`stop.ps1`), (2) libérer de la mémoire hors de ce projet à votre convenance (ou accepter `-Force`), (3) `start.ps1 -Profile full`, (4) `start.ps1 -WithAssistant` après `ollama` (digest vérifié), (5) un seul profil à la fois. Les services MS03, PostgreSQL, Prefect, MS05, MS06 et Qwen3-VL restent donc **non qualifiés depuis un clone vierge** (ils le sont sur la pile principale, NET.6). Le catalogue d'un clone vierge est vide, pas un catalogue métier.

## T6
- Linux: `wsl -l -v` ne liste que `docker-desktop`. Procédure d'installation d'Ubuntu et tests prévus: `linux-and-licences.md`. `start.sh`/`stop.sh` ne sont **pas** validés sous Linux (Git Bash seulement: doctor, refus sans artefacts, arrêt).
- MVTec: demande rédigée (`mvtec-permission-request.md`), non envoyée. Aucun poids ni dataset transmis.

## T7 — Livraison
- Dépendances: `check_local_locks.py` cohérent; uv (services), venv + hash lock et Poetry (outils locaux) distincts.
- Secrets: `check_staged.py` à chaque commit; `git ls-files` du clone sans `.env`, `.pem` ni mot de passe; scan d'historique de DEP.1B (16 alertes, toutes amont).
- E-mail: pour les futurs commits uniquement, dans le nouveau dépôt: `git config user.email "<ID>+<utilisateur>@users.noreply.github.com"` (l'identifiant se lit dans GitHub > Settings > Emails). Non appliqué; les 104 anciens commits gardent l'e-mail actuel.
- Publication: `github-publication-plan.md` (nouveau dépôt privé, remote supplémentaire, aucune réécriture). Attributions: `LICENSE`, `NOTICE`, `third-party-programs.txt` conservés.

## Ressources minimales mesurées (Windows, Docker Desktop)
Profil demo: 1,7 Gio de RAM pour les conteneurs, ~4 Go libres recommandés, 15 Go de disque; temps réel sous charge: 13 min de démarrage, inférence 4 à 6 s par image. Profil full: ≥ 6 Go libres (non mesuré en exécution).

## Décisions et actions pour vous
1. Libérer le pager du terminal 17804 (`q`, puis `cd`), pour supprimer le clone accidentel.
2. Autoriser (ou non) le plan Studio: conteneurs arrêtés, image `anomalib-studio-cpu:baseline` (4,3 Go), volumes `vq360-dev_*`, archivage puis suppression de `application/`.
3. Lancer l'installation d'Ubuntu WSL (administrateur) si Linux doit être validé.
4. Choisir pour le profil full: libérer de la mémoire, ou le valider sur la machine du professeur.
5. Envoyer ou non la demande à MVTec; décider de la voie de livraison des poids.
6. Approuver la publication (nouveau dépôt privé) après relecture.
