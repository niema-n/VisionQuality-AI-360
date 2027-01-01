# L16.1B — Déploiement de l'observabilité dans la pile principale et clôture

Date : 2026-12-29. Pile principale passée de `:net10` à `:net11` (sept API) avec le profil d'observabilité. Aucun entraînement, aucune promotion, aucun push ; L16.2 non commencée.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Sauvegarde et tags | **GO** | `VisionQuality-Backups/pre-l16-1b-20261229` : 13 archives avec SHA-256, dumps PostgreSQL de MS03 et MS07 restaurés en conteneurs jetables, SQLite intègres, 316 fichiers d'artefacts MS04 présents (`ok: true`, 395 s, `backup-verification.txt`). Tags d'avant : `tags-before.txt`, `images-before.txt` |
| T2 Scénarios isolés, inhibitions, MLflow et MS07 | **GO partiel** | Inhibition Alertmanager prouvée ; MLflow arrêté : `VQModelTrackingDown` critique après environ 255 s puis résolue ; supervision de l'autorité MS07 par un job HTTPS dédié (cible `up` en pile principale). **Non exercées de bout en bout** : métriques vidéo, dérive, erreurs de vision, revues (voir `scenarios-isolated.md`) |
| T3 Déploiement net11 et jeton | **GO** | `l15c_stack.py up` : 10 projets en code retour 0 ; jeton de scrape et mot de passe Grafana générés dans `deploy/.state/observability/` (ignoré par Git, jamais affichés) ; 11 images `:net11` en marche ; volumes inchangés |
| T4 Cibles, tableaux, alertes, ressources, persistance | **GO** | 11 cibles `up` sur 11 (7 API, autorité MS07 en HTTPS, cAdvisor, Prometheus, Alertmanager) ; 5 tableaux, 57 requêtes, 0 erreur, 36 avec données ; aucune alerte active ; `/metrics` 401 sans jeton ou avec un faux jeton, 200 avec le bon (3 services testés) ; seul Grafana publié, sur 127.0.0.1 ; ressources du profil environ 300 Mio ; après redémarrage de Prometheus et Grafana, et après le retour arrière, les mesures antérieures restent lisibles |
| T5 start, stop, check | **GO** | `l15c_stack.py` : projet `obs` et images `net11` par défaut, `check` couvre 27 services ; lanceur portable : `--with-observability` (`start.ps1 -WithObservability`, `start.sh`), arrêt sans suppression de volume ; 3 tests (`deploy/tests/test_observability_profile.py`) passent |
| T6 Rollback réel puis restauration | **GO** | `L15C_OBSERVABILITY=off up` : les images reviennent **exactement** à celles d'avant (comparaison de `tags-before.txt`), 19/19 sains, `check` OK ; profil arrêté, 3 volumes d'observabilité conservés ; puis `up` : 24 conteneurs, `check` OK sur 27 services, 11 cibles `up` |
| T7 Conteneurs, 150 scores, fichiers gelés, matrice | **GO** | 19 conteneurs métier sains + 5 d'observabilité (le récepteur local n'a pas de contrôle de santé) ; 150 scores identiques **après le déploiement et après la restauration** ; 35 fichiers gelés identiques ; matrice : ligne 11 **Réalisé** avec limites |
| T8 Documentation et commit | **GO** | ce rapport, `docs/observability/README.md`, README, matrice |

## Points d'attention

- **Tag `:pre-net5` déplacé** : `backup_main.py` retague les images courantes en `:pre-net5` à chaque exécution ; l'ancien tag pointait vers des images plus anciennes (elles restent sur le disque, sans tag). Le retour arrière de cette phase ne s'appuie pas dessus mais sur les tags d'origine (`:net10`, `:net9`, `:net7`, `:l15b`), tous conservés.
- **MS07** passait par l'image `vq360-ms07:l15b` (non reconstruite jusque-là) : elle est maintenant `:net11` (même code d'authentification, plus la bibliothèque d'observabilité). Le contrôle JWT, les 150 scores et `check` n'ont montré aucune régression ; le retour arrière revient à `:l15b`.
- **Dépendance observée** : arrêter MLflow rend MS02 non prêt ; les alertes en cascade sont réelles.
- **Docker** : le réseau d'observabilité utilise un sous-réseau explicite (`observability/compose.subnet.yaml`, `10.239.45.0/28`) parce que les plages automatiques de Docker sont épuisées sur cette machine.
- Les seuils d'alerte restent des choix d'ingénierie non calibrés sur du trafic réel ; aucune notification externe.
- Le job de l'autorité n'a pas été qualifié en pile isolée (réseau inaccessible) : il l'a été directement sur la pile principale, cible `up`.

## Commandes

```
python services/visionquality-frontend/deploy/l15c_stack.py up        # net11 + observabilité (défaut)
python services/visionquality-frontend/deploy/l15c_stack.py check
L15C_OBSERVABILITY=off python services/visionquality-frontend/deploy/l15c_stack.py up   # retour arrière
docker compose -p vq360-l15c-obs down                                   # arrête le profil, volumes conservés
```

Grafana : `http://127.0.0.1:3300` (utilisateur `admin`).
