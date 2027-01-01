# NET.6 : migration de la pile principale (2026-12-25)

Pile principale = projets `vq360-l15b-verify-*` et `vq360-l15c-*`, mêmes noms, ports (8453 MS01, 8129 MS02, 8133 MS03, 8134 MS04, 5505 MLflow, 9234 MS07, 9236 MS06, passerelle HTTPS 9543), réseaux, volumes et state. Les 35 fichiers gelés sont identiques. Aucun push, aucun entraînement, aucun volume ni donnée supprimé, aucun nettoyage Docker global. Preuves brutes : `docs/refactoring/net6/`.

## T1 · Préflight et sauvegarde

**Arrêts `Exited (255)`.** Preuves : les six conteneurs concernés (MS01, MS02, registre MS04, MLflow, portail, passerelle) ont la même heure de fin, `2026-12-23T10:26:55.8-.9Z` (écart < 0,1 s), code 255, `OOMKilled=false`, aucune erreur Docker, politique de redémarrage `no`. Les journaux de Docker Desktop montrent un lancement de l'application à `10:26:04Z` le même jour. Conclusion appuyée par les preuves : un redémarrage du moteur Docker a interrompu tous les conteneurs sans politique de redémarrage, et seuls ceux avec `unless-stopped` sont revenus. **La cause qui a arrêté Docker auparavant n'est pas établie** : l'ordinateur n'avait pas redémarré (démarrage `06:37Z`), les journaux système de la fenêtre ne contiennent rien d'exploitable et les journaux de Docker antérieurs au 23 décembre soir ont été supprimés par rotation.

**Capacité.** Machine virtuelle Docker : 16 Go, 7,8 Go disponibles au moment du contrôle ; hôte : 4,9 Go libres sur 31,6 Go, disque 82 Go libres. Besoin estimé : 1,4 Go de services supplémentaires, Ollama 1,9 Go (déjà résident), pics de construction ≈ 1,5 Go. Marge jugée suffisante ; mesurée après migration : 3,8 Go libres sur l'hôte avec la pile complète et le modèle chargé (les autres projets de la machine occupent 6,6 Go de conteneurs).

**Sauvegarde** (`docker/migration/backup_main.py` + `verify_backup.py`, dossier `VisionQuality-Backups/pre-net6-20261225-140801`, ACL réservées à l'utilisateur et à SYSTEM) :
- PostgreSQL (MS07, MS03) : `pg_dump -Fc` pendant l'exécution, puis arrêt gracieux des conteneurs (SIGTERM, conservés) avant l'archivage à froid de chaque volume ; SQLite (WAL) archivé après arrêt propre, donc checkpointé.
- 11 volumes archivés en lecture seule, 13 empreintes SHA-256 recalculées : 0 écart ; état (56 fichiers de secrets/TLS), `docker inspect`, bundle Git.
- Restaurabilité, sans toucher aux volumes d'origine : archives extraites en tmpfs, `PRAGMA integrity_check` = `ok` pour les 6 bases SQLite (MLflow, registre MS04, MS01, MS05, Prefect, MS06) ; les deux dumps PostgreSQL restaurés dans un serveur temporaire (9 tables chacun, comptes de lignes MS07 identiques à ceux de la base d'origine : 17 comptes, 1 887 événements d'audit) ; 316 fichiers d'artefacts MS04 du manifeste L15 tous présents et identiques (12 fichiers ajoutés depuis).
- Onze tags `:pre-net5` créés sur les anciennes images locales (aucune supprimée).

## T2 · Réutilisation du jeton de service dans MS03

`SessionAuthority` de MS03 (publication) réutilise maintenant son jeton de service (≤ 60 s) jusqu'à 10 s avant l'expiration, sous verrou, et l'oublie après toute erreur ; les décisions de session ne sont jamais mises en cache ; toute erreur de transport ou de contrat reste fail-closed (`AuthorityUnavailable`). Six tests unitaires + 9 tests existants : 15 réussis. Mesures réelles contre un MS07 isolé (`docs/refactoring/ms03-authority-live.json`) :

| Contrôle | Résultat |
|---|---|
| premier appel / appel suivant | 887–931 ms / 96–158 ms, 1 échange |
| 8 appelants simultanés | 1 seul échange |
| renouvellement sur 66 s | 2 échanges (attendu 2) |
| session utilisateur supprimée, jeton de service en cache | refusée immédiatement (`(False, False)`, 73 ms) |
| identité technique `svc-ms03-publication` désactivée | un nouveau jeton ne peut plus être obtenu ; le jeton en cache est refusé **dès l'appel suivant (fenêtre résiduelle mesurée ≈ 1 s**, résolution de la mesure ; MS07 vérifie l'état du compte à chaque introspection) ; réactivation : fonctionne de nouveau |
| autorité arrêtée | `AuthorityUnavailable` : publication refusée (fail-closed) |

Délais inchangés (3 s).

## T3 · Politique de redémarrage

`restart: unless-stopped` est généré par `l15c_stack.py` (`RESTART`) pour les **19 services permanents** seulement : MS07 (db, api, authority), MLflow, registre MS04, MS03 (db, object-storage, api), MS01 (inspections, data, gateway), MS02, MS05 (api, worker, prefect), MS06, portail (frontend, workbench), passerelle HTTPS. Exclus : `migrate`, `object-init` (une fois), `publisher` et `job` (profils), enrôlement, tests, entraînements, et l'ancien Studio. Les 19 conteneurs ont un contrôle de santé, `RestartCount` = 0, et `l15c_stack.py check` signale désormais `RESTART_LOOP` (état `restarting` ou plus de 5 redémarrages) pour que la politique ne masque pas une boucle. Ordre de démarrage : l'ordre des projets de `l15c_stack.py` et les `depends_on` des fichiers Compose.

## T4 · Migration contrôlée (images `:net6` construites depuis les fichiers suivis)

| Étape | Service | Résultat |
|---|---|---|
| 1 | MS07 (image `l15b` conservée, politique appliquée) | sain ; comptes identiques à la sauvegarde |
| 2 | MLflow `vq360-ms04-tracking:net6`, registre `vq360-ms04-registry:net6` | sains ; 5 expériences, 13 modèles enregistrés ; bases tracking et gouvernance inchangées |
| 3 | MS03 `visionquality360-data-engineering:net6` (MinIO conservé) | sain ; catalogue PostgreSQL vide comme dans la sauvegarde |
| 4 | MS01 (`vq360-ms01:net6`, `data` en `net6`) et MS02 `vq360-ms02:net6` | sains |
| 5 | MS05 `vq360-ms05:net6`, MS06 `vq360-ms06:net6` | sains (modèle Ollama présent) |
| 6 | portail `vq360-frontend:net6`, workbench `vq360-studio-workbench:net6`, passerelle HTTPS | sains |

L'ancien Studio (`anomalib-studio-cpu`, `vq360-l15c-anomalib-studio`) n'a pas été redémarré : ils restent `Exited (137)`. Aucun échec critique, donc aucun retour arrière nécessaire.

**Retour arrière vérifié** (composant critique MS02) : `main_stack.py rollback ms02` recrée MS02 avec l'ancienne image `vq360-ms02:l15` (sain), puis `up ms02` revient à `net6` (sain). Les données se restaurent uniquement dans des volumes neufs (jamais par-dessus l'original) ; la restaurabilité des archives est prouvée par T1.

## T5 · Qualification de la pile principale

| Vérification | Résultat |
|---|---|
| Parcours portail par la passerelle (`l15c_stack.py verify`) | 9/9 : anonymes refusés (401 ×6), rôles et audiences, lectures MS01–MS05, mauvaise audience refusée, rotation du refresh avec détection de réutilisation, assistant qui consulte MS04 et MS01 avec le vrai modèle, abstention sans délégation, révocation à la déconnexion |
| Sept microservices par leurs API (`verify_services.py`) | 7/7 |
| Inspections avec provenance du registre | Bottle et Metal Nut : `experimental_no_anomaly`, nom et version de registre vérifiés ; Screw : `human_review_required`, `predictive_no_go`, mode `diagnostic` |
| MS02 HTTP authentifié (comptes humains existants, aucune identité créée) | 150 images : écart de score 0,0, décisions identiques ; 401/403/404/413/415/422 conformes |
| Résolution MS04 (identité `svc-ms02-registry`) | poids Bottle et Metal Nut = SHA-256 figés ; Screw non résolu |
| Catalogue MS03 via la passerelle | 200 (catalogue PostgreSQL vide : aucune version publiée dans les données persistantes) ; 401 anonyme ; 401 mauvaise audience ; 403 viewer. Les 2 jeux de données de MS03 sont lus par les routes fichier |
| MLflow et Model Registry | 5 expériences, 13 modèles enregistrés, versions DEPLOYED inchangées |
| MS05 / Prefect | exécution manuelle acceptée (202) et réussie ; jeton d'une autre audience refusé |
| MS06 avec Qwen3-VL 2B (digest épinglé) | 5/5 : outils MS04 et MS01 réellement appelés, citations avec SHA-256, délégation d'une mauvaise audience refusée (401), demande de suppression et de divulgation refusée, isolation des conversations |
| Chrome | opérateur : 7 écrans (enregistrement MS01 par l'interface, flux WebSocket) ; administrateur : 12 écrans dont Data Studio, ML Studio, série simulée, administration et assistant sourcé |
| WebSocket | connecté, images traitées (≈ 4 images/s) ; les images sont classées « produit inconnu » : **la reconnaissance mécanique n'est pas qualifiée** |
| `MS04_QUALIFICATION` | `false` sur le registre principal (aucun test de rollback positif n'a été exécuté sur la pile principale) |
| Fichiers gelés | 35 identiques |
| DRIFT | `l15c_stack.py check` : `ok: true`, 22 services `OK`, plus aucun DRIFT (`ms02/api`, `ms03/api`, `portal/studio` résolus) |

Écritures de test dans la pile principale (consignées, non supprimées) : MS01 +4 inspections (Bottle, Metal Nut, Screw, une par le navigateur ; images perturbées d'un pixel), MS05 +3 exécutions et +14 rapports, MS06 +1 conversation ; MS04 et MLflow inchangés.

## T6 · Architecture, ressources, ressources conservées

**Plus aucun environnement Studio** (`architecture_audit.py`, 19 conteneurs) : aucune image dérivée de `anomalib-studio-cpu:baseline`, aucun marqueur `/app/application`, `application/backend`, `.venv/bin/python` ou `src/anomalib` dans les commandes, points d'entrée, montages ou variables ; MS02 : interpréteur `/opt/venv/bin/python` (Python 3.13.18), distribution `anomalib` **2.9.0** installée depuis `site-packages`, ni `/app/src` ni `/app/application` ni `/app/.venv`. Seules images locales non `net6` : `vq360-ms07:l15b` (MS07 inchangé) et `vq360-ms03-minio:l05` (MinIO, données conservées).

**Ressources** (19 conteneurs de la pile principale) : 2 759 MiB au repos ; 2 754 MiB pendant une consultation MS06 ; modèle Ollama 1,88 Gio (CPU) ; hôte : 3,8 Go libres avec tout actif.

**Ressources locales conservées mais inutilisées** : image `anomalib-studio-cpu:baseline` et les deux conteneurs Studio arrêtés ; dossier `application/` (231 Mo de données Studio, ignoré par Git) ; images `:l15`, `:l12bis`, `:l16`, `:l07`, `:l05`, `:l06` (également sous `:pre-net5`) ; images et volumes de la pile isolée `net4` ; sauvegarde `pre-net6-20261225-140801` ; `deploy/.state/vq360-l15b-verify/studio-isolated`.

## Commandes

```
python docker/migration/backup_main.py <dossier-neuf>        # sauvegarde vérifiée (arrête les conteneurs, sans les supprimer)
python docker/migration/main_stack.py build                   # images :net6 depuis les fichiers suivis
python docker/migration/main_stack.py up ms07 ms04-tracking ms04-registry ms03 ms01 ms02 ms05 ms06 portal gateway
python services/visionquality-frontend/deploy/l15c_stack.py check
python docker/migration/main_stack.py rollback <projet>      # anciennes images, mêmes volumes
python docker/migration/qualify_main.py docker/net4/verify_services.py
```
