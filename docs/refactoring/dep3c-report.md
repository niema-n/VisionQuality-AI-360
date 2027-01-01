# DEP.3C / DEP.3C.B - Monitoring avance et Human-in-the-loop

Commits : `662e1917` (code, tests unitaires) puis le commit de qualification DEP.3C.B (cette version du rapport).
Verdict : **GO partiel** (T1, T2, T3, T5, T6 qualifies de bout en bout ; T4 partiel ; la video n'a pas ete exercee).

## Methode et garde-fous

- Sauvegarde verifiee `VisionQuality-Backups/pre-dep3cb-20261230` (13 archives SHA-256, dumps PostgreSQL restaures, 316 artefacts MS04) avant l'arret de net12.
- Pile jetable `vq360q3c` (sous-reseau 10.252.82.0/23, ports 94xx/86xx), images alias `:q3c` des images de la pile principale, sauf MS05 reconstruit depuis les sources (nouvelles metriques). **net12 n'a pas ete modifie ni redeploye.**
- Plancher RAM : exception de 5 Gio accordee par l'utilisateur pour cette phase (4,2 Gio mesures au depart ; 7,9 Gio apres abandon du cache de la VM Docker, sans toucher WSL ni Docker Desktop). Surveillance toutes les 2 s : minimum observe 3,6 Gio, jamais sous 3 Gio. Plancher par defaut de 8 Gio retabli.
- Labels : **labels de qualification** = verite terrain du split de test public (good / broken), poses par le vrai endpoint de revue de MS01 avec le motif `DEP3C qualification label ... not a human review`. Ce ne sont pas des revues humaines. Les donnees sont dans la pile jetable, supprimee ensuite.

## Resultats

| Tache | Verdict | Preuve |
|---|---|---|
| T1 parcours prediction -> revue -> label -> evaluation MS05 | GO | 20 inspections reelles (bottle, metal_nut, screw) via MS01 -> MS02 -> registre MS04, 17 revues par le compte `quality_manager` (le role operateur est refuse, 403), rejeu de la meme revision = 409 (aucun doublon), deux cycles MS05 successifs sans changement. `docs/refactoring/dep3c/labels-run.json` |
| T2 metriques exportees = calcul independant | GO | `compare-labels.json` : 48 valeurs (etats des labels, cellules de confusion, couverture, precision, rappel, FPR, exactitude, abstentions) identiques ; Screw : toutes les decisions `human_review_required`, comptees a part, jamais dans la matrice |
| T3 derive Evidently -> Prometheus -> Alertmanager | GO | reference de 40 inspections, puis 36 inspections assombries (x0,45) : `vq360_quality_drift_detected=1` (visuel, score, decision), `VQDriftDetectedProduction` declenchee puis **resolue** (`alert-sink-notifications.json`) apres re-baselinage par le responsable qualite. Les durees `for` (1 h, 6 h) ont ete ramenees a 1 min dans une **copie** des regles montee dans Prometheus de la pile jetable ; les regles du depot sont inchangees |
| T4 erreurs, video, revue | GO partiel | revues : `vq360_reviews_total` = 7 defect / 9 normal / 1 unresolved = 17 revues postees ; erreurs controlees : image illisible 422, mauvais type 415, produit inconnu 422 (refus en amont, `vq360_vision_errors_total` reste vide : aucune panne d'inference n'a ete provoquee) ; **video non exercee** (portail et flux non demarres) |
| T5 healthcheck `obs-alert-sink`, MS02 pendant une panne MLflow | GO | sink `healthy` dans la pile jetable. MLflow arrete 75 s : `/health/ready` de MS02 reste 200 ; a chaque renouvellement du bail (30 s, `LEASE_SECONDS`) la requete bloque plus de 3 s (delai de la sonde) avant de repondre 200 (+32,7 s et +62,2 s). Pas de passage a non pret, contrairement a l'observation de L16.1B sous forte charge. Donc : degradation de latence au renouvellement, pas d'indisponibilite ; comportement fail-closed conserve |
| T6 `VQLabelCoverageLow` | GO | declenchee en direct dans la pile jetable (couverture bottle < 20 % avec plus de 20 inspections en attente), notification recue ; test `promtool` conserve ; seuils du depot non modifies |
| T7 nettoyage et non-regression | GO | 13 conteneurs, 13 volumes, reseaux et alias `:q3c` de la qualification supprimes (prefixe `vq360q3c`), rien d'autre ; net12 restaure : 24 conteneurs sains, `check` OK, 11 cibles sur 11, 35 fichiers gelés identiques, 150 scores identiques |
| T8 documentation | GO | ce rapport, matrice (ligne 20) |

## Limites

- Evenements video (`vq360_video_*`) et erreurs d'inference serveur : couverts par tests unitaires uniquement.
- Le `for` raccourci rend la qualification de la chaine d'alerte plus rapide mais ne prouve pas la duree de 1 h / 6 h (prouvee par `promtool`).
- Les images MS05 de la pile principale (`:net11`) ne contiennent pas encore les nouvelles metriques : **deploiement non fait**, a decider.
- Le libelle de la metrique `labelled_records{state="abstained"}` : compte toutes les abstentions, qu'elles soient labellisees ou non (precise dans le texte d'aide).


---

# DEP.3C.C - Clôture du monitoring et déploiement net13

Verdict : **GO**. Les qualifications isolées ont réussi, `net13` est déployé (MS05 seulement), le rollback réel vers `net11` puis la restauration de `net13` sont démontrés.

## Qualification isolée (pile jetable `vq360q3c`, détecteur activé, flux simulé)

| Tâche | Résultat |
|---|---|
| T1 vidéo (SIMULATION, pas de capture physique) | 1 flux séquentiel de 40 images : 7,23 FPS, latence p50 139 ms, p95 213 ms, 1 image abandonnée, 1 demande de réauthentification ; 3 flux concurrents de 20 images (la limite) : 4,7 à 6,0 FPS, p95 315 à 348 ms ; le troisième flux a reçu des réponses `error` (18 images) : rejeté, jamais traité. Côté Prometheus : `vq360_video_sessions_total`, `frames_processed_total` (144) et `frames_dropped_total` (29) cumulés sur les deux passages du script (le premier a été interrompu par une erreur de mon script, corrigée) `docs/refactoring/dep3c/video-metrics.json` |
| T2 erreur serveur contrôlée | arrêt du registre MS04 : `vq360_vision_errors_total{service="ms02",code="models_not_ready"}` = 24 et `registry_unavailable` = 1 ; le comportement normal de MS02 n'a pas été modifié ; remise en marche, inspection suivante 201 `vision-errors.json` |
| T3 Grafana et dérive | les 4 panneaux ajoutés au tableau MLOps (couverture, états, matrice de confusion, ratios) interrogés via l'API Grafana de la pile jetable renvoient des séries (1, 4, 6, 1). Dérive : après le retour à la distribution initiale (mêmes images, **sans re-baselinage**, fenêtre glissante de 40) les trois familles repassent à 0 et `VQDriftDetectedProduction` est résolue. Note : un premier retour avec un autre mélange de classes laissait `score` et `decision` en dérive (le mélange avait changé) ; seul le retour à la même distribution résout |
| T4 fail-closed | registre MS04 arrêté : MS01 répond 503 `upstream_unavailable` (dans le bail et après) ; `/health/ready` de MS02 reste 200 un moment puis passe à **503 environ 71 s** après l'arrêt (bail de 30 s expiré, requêtes de résolution bloquées), et revient à 200 environ 5 s après le redémarrage ; inspection suivante 201 `ms02-registry-outage-probe.txt`. Une panne de MLflow seul ne rend pas MS02 indisponible (DEP.3C.B) |

Paramètres propres à la qualification, absents de la production : `MS05_DRIFT_WINDOW=40` (200 en production), durées `for` raccourcies à 1 min dans une copie des règles. Aucun seuil scientifique ni comportement de MS02 modifié.

## Déploiement `net13` (pile principale)

- Sauvegarde vérifiée `VisionQuality-Backups/pre-dep3cc-20261231` (restauration des dumps, 316 artefacts MS04) avant l'arrêt de la pile.
- Composant modifié : **MS05 uniquement** (image `vq360-ms05:net13`, nouvelles métriques) ; `l15c_stack.py` : variable `L15C_MONITORING` (`off` = rollback, MS05 en `net11`, aucun schéma à rétrograder). `net12` et `net11` conservés.
- Observabilité : tableau MLOps (4 panneaux), règle `VQLabelCoverageLow` (rechargement à chaud de Prometheus), healthcheck de `obs-alert-sink` (le conteneur est maintenant `healthy`).
- **Rollback réel** : `L15C_MONITORING=off` : les 3 conteneurs MS05 repassent en `net11` et sont sains ; `check` lancé immédiatement après a répondu `ok=false` (services encore en redémarrage), puis `ok=true` après stabilisation ; restauration en `net13`.
- Fin : 24 conteneurs sains, `check` OK, 11 cibles Prometheus sur 11, 35 fichiers gelés identiques, 150 scores identiques (bottle 42, metal_nut 44, screw 64). Sur la pile principale, les métriques de labels existent désormais (production : labels réels de MS01, couverture bottle 0, metal_nut 0, screw 1,3 %) ; la pile jetable (volumes distincts, supprimée) n'a écrit aucune donnée opérationnelle.
- Qualification : exception RAM de 5 Gio, minimum observé 3,2 Gio, jamais sous 3 Gio ; plancher de 8 Gio rétabli.

## Limites

- La vidéo reste simulée : aucune validation sur flux physique.
- Le rejet du troisième flux concurrent est observé côté client ; son mécanisme (limite par identité ou par nombre de flux) n'a pas été analysé ici.
- `vq360_vision_errors_total` ne compte que les échecs de MS02 observés (readiness et résolution du registre) ; une panne d'inférence sur un modèle chargé n'a pas été provoquée.
