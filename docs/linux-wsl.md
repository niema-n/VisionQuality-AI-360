# Linux (Ubuntu 24.04 sous WSL2) — commandes et état de qualification

Windows reste l'environnement principal. Ubuntu WSL2 ne sert qu'aux essais de portabilité Linux ; ce n'est **pas** une machine Linux native.
Qualification réalisée en DEP.3B.3 (diagnostic) puis DEP.3B.3B (démarrage réel, intégration Docker Desktop activée par le propriétaire).

## Prérequis constatés

| Élément | Constaté |
|---|---|
| Ubuntu 24.04.5 LTS, WSL2 | présent |
| Docker | 29.9.3 (moteur de Docker Desktop, via l'intégration WSL), Compose 5.7.0 ; aucun second moteur installé |
| Python | 3.12.3 ; `venv` sans `pip` (paquet `python3-venv` absent) : `pip` est amorcé avec `get-pip.py` officiel dans un environnement utilisateur |
| Poetry | 2.5.3 dans `~/.vq360-poetry` (environnement isolé, hors dépôt) ; `poetry check --lock` OK, `poetry install --with dev --dry-run` OK, `tools/check_local_locks.py` OK |

## Commandes (depuis un clone dans le système de fichiers Linux, jamais depuis `/mnt/c`)

```bash
git clone /mnt/c/Users/<utilisateur>/Projects/VisionQuality-AI ~/vq360-linux   # dépôt local, pas GitHub
cd ~/vq360-linux
bash start.sh doctor                    # contrôles seulement, ne démarre rien
bash start.sh --profile demo            # profil de démonstration
bash stop.sh                            # arrêt propre, volumes conservés
python3 deploy/vq360.py status          # conteneurs et adresse du portail
python3 deploy/vq360.py verify          # parcours réels (5 contrôles)
# artefacts (non distribués) : python3 deploy/vq360.py artifacts import <dossier> ; verify
# environnement de test hors dépôt
python3 -m venv --without-pip ~/.vq360-testenv   # puis get-pip.py, puis pip install pytest pyyaml
~/.vq360-testenv/bin/python -m pytest -q deploy/tests -rs
```

Pour coexister avec une autre pile : `VQ360_PREFIX=vq360lx VQ360_SUBNET_BASE=10.248.52` (la qualification a utilisé ce préfixe, volumes et réseaux séparés).

## Résultats réels (profil demo, préfixe `vq360lx`)

| Contrôle | Résultat |
|---|---|
| `doctor` (artefacts importés et vérifiés par SHA-256) | code 0 ; avec Docker non joignable, message explicite sur l'intégration WSL |
| `start.sh --profile demo` à froid côté Linux (images construites depuis les fichiers suivis, cache Docker partagé) | code 0 en 360 s, 11 conteneurs sains |
| `verify` | 5 contrôles sur 5 : refus anonymes, rôles et audiences, inspections Bottle/Metal Nut avec provenance du registre, Screw restreint, registre (16 versions), services hors profil indisponibles et non simulés (MS05 502) |
| `stop.sh` | code 0 en 33 s, 6 volumes et secrets conservés |
| Reprise | code 0 en 263 s, mêmes 11 conteneurs ; 14 comptes et 6 inspections **identiques** avant et après |
| Idempotence (relance sans arrêt) | code 0 en 160 s, 11 conteneurs sains |
| Erreurs | profil inconnu : code 2 ; port occupé ou invalide : message clair ; artefact corrompu : refusé (`corrupt (size)`) ; artefacts absents : refus (code 2) ; Python absent : code 1 ; chemin avec espaces : 0 erreur |
| `pytest deploy/tests` | 36 réussis, 1 ignoré (la déclaration de la pile principale lit les preuves du propriétaire, absentes d'un clone) |

## Défauts propres à Linux trouvés par l'exécution et corrigés

1. Fichiers générés par un conteneur root (`-u 0`) dans un montage : sous Linux ils restent à root (le lanceur ne pouvait plus écrire `ms03-service-secret`). `net4.reclaim()` rend ces dossiers à l'utilisateur de l'hôte.
2. `verify` : le script tourne dans un conteneur non-root et ne pouvait pas écrire `/out` ; il tourne maintenant avec l'identité de l'hôte (`--user`).
3. Les piles isolées utilisaient le sous-réseau d'authentification de la pile principale (`10.239.46.0/26`) : conflit d'adresses dès que la pile principale tourne. `VQ_AUTH_SUBNET` suit maintenant `VQ360_SUBNET_BASE`.
4. Port encore tenu quelques secondes après `stop` : le contrôle attend jusqu'à 12 s avant de signaler un conflit.
5. Valeur de port invalide dans `.env` : message au lieu d'une trace Python.
6. Test d'observabilité périmé (attendait `ms07:net11`, la pile est en `net12`) : corrigé ; ignoré dans un clone sans preuves du propriétaire.

## Limites

- Ubuntu sous WSL2, pas une machine Linux native ; Linux natif non testé.
- Profil `full` non démarré sous Linux ; assistant Ollama, observabilité et Kubernetes non rejoués sous Linux.
- Le dossier d'état `.vq360/state/secrets` est en 0644 (les services non-root lisent les secrets par montage) : sur une machine partagée, restreindre l'accès au clone.
- Les artefacts (poids MVTec) ont été importés depuis une copie locale du propriétaire (`VQ360 clean test`) ; pas de livraison autonome à un tiers.
- RAM de l'hôte pendant la campagne : minimum 2,30 Gio, 457 échantillons (≈ 15 min) sous 3 Gio, aucun sous 2 Gio ; seuil de 8 Gio rétabli.
