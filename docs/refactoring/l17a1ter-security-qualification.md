# L17.A.1ter — Qualification finale de sécurité

> Suite donnée : voir `l17a2pre-residual-risks.md` (exceptions `orjson` et `libxml2` appliquées, workbench `net18` déployé, image PostgreSQL corrigée non obtenue).

Aucun push, aucun dépôt distant, aucun entraînement, aucun changement de modèle, de seuil ou de fonctionnalité, **aucune exception CVE ajoutée**, aucun déploiement dans la pile principale (inchangée).

## Verdict

| Décision | Verdict |
|---|---|
| Publier l'instantané `VQ360-delivery` dans un dépôt privé | **GO** (secrets, droits et intégrité inchangés depuis L17.A.1) |
| Affirmer que la chaîne de sécurité est verte | **NO-GO** : trois CRITICAL non approuvés ou non corrigés subsistent (voir T2, T4, T5) |
| Déployer le workbench `net18` | **NO-GO** tant que le CRITICAL `orjson` n'est pas décidé : la politique bloquante l'interdit et aucune exception n'a été ajoutée |

| Tâche | Verdict |
|---|---|
| T1 Avis officiels, versions, dépendances transitives | GO |
| T2 `orjson` dans l'environnement DVC | **NO-GO technique** : aucune version corrigée n'existe ; exception proposée, non appliquée |
| T3 Reconstruction MS02 et workbench (`pyarrow 26.0.1`) | GO : MS02 déjà corrigé, workbench `net18` construit et qualifié en isolation |
| T4 CRITICAL de MinIO, cAdvisor, PostgreSQL | GO (analyse) ; **un constat nouveau sur `postgres:17-bookworm`** |
| T5 Scan des candidats, politique, déploiement, rollback | GO partiel : scans faits ; **aucun déploiement ni rollback** (conditions non satisfaites) |
| T6 Non-régression | GO |
| T7 Livraison et rapports | GO |

## T1 — Avis officiels

### `pyarrow` : `CVE-2026-111497`

- Nature : **faille Brotli**, pas de `pyarrow` lui-même : écriture hors limites dans le décodeur Brotli 1.0.3 à 1.2.0, corrigée en Brotli 1.2.1 (rapport Trivy : « Out-of-Bounds Write in Google Brotli Decoder »).
- Les roues `pyarrow` embarquent Brotli de façon statique : mettre à jour la bibliothèque système ne change rien. **Version corrigée : `pyarrow 26.0.1`** (suivi Arrow GH-55165, notice OSV).
- Sources : [OSV CVE-2026-111497](https://osv.dev/CVE-2026-111497) ; [Arrow 26.0.1 Upgrade Guide](https://datalakehousehub.com/blog/arrow-26-0-1-upgrade-brotli-cve/) (source secondaire : l'annonce Apache d'origine n'a pas été relue ici).
- État mesuré : sources suivies `pyarrow==26.0.1` (`docker/ms02-base/constraints.txt`, verrous MS03, MS04, MS05) ; **MS02 `net16` : 26.0.1** ; base `vq360-ms02-base:net14` : 26.0.1 ; **workbench `net7` : 23.0.1 (vulnérable)** ; l'étiquette locale périmée `vq360-ms02-base:cpu` : 23.0.1 (la CI reconstruit la base depuis les contraintes).

### `orjson` : `CVE-2026-120506` (et `CVE-2026-120505`)

- Nature : écriture hors limites dans le sérialiseur compact (`dumps` de tableaux imbriqués) pouvant mener à l'exécution de code. Versions affectées : `orjson 3.10.6` à `3.13.0` sur toutes les plates-formes, plus certaines roues 3.8.x (3.8.4 à 3.8.9).
- **Aucune version corrigée publiée en amont** à la date des sources (mi-décembre 2026) ; les sources divergent sur l'attribution entre `120505` et `120506`. Une seule base (Mend) cite `3.8.10`, non confirmée par l'éditeur ; un fork tiers (`meteorjson`, Trail of Bits) existe et n'a pas été adopté.
- Sources : [Debian security tracker](https://security-tracker.debian.org/tracker/CVE-2026-120506) ; [Corgea](https://corgea.com/research/orjson-unpatched-serialization-rce-parser-differential-december-2026) ; [Trail of Bits](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/) ; [BleepingComputer](https://bleepingcomputer.com/news/security/unpatched-critical-orjson-python-library-flaws-allow-code-execution).

### Chaîne de dépendances transitives (mesurée dans l'image DVC)

`dvc 3.67.1` → `dvc-data 3.18.3` (exige `orjson>=3,<4` sur CPython) et `sqltrie 0.12.0` (`orjson` sans borne) → **`orjson 3.13.0`** (verrou `services/ms03-data-engineering/dvc-tool/uv.lock`). Le workbench reçoit `orjson` en copiant `/opt/dvc` depuis l'image DVC ; ni MS02 ni les autres services ne l'utilisent.

## T2 — `orjson` : pas de solution compatible

- Aucune version corrigée à installer. Une rétrogradation n'est pas une solution vérifiable : les roues Python 3.13 n'existent qu'à partir de `3.10.7`, toutes dans la plage affectée ; remonter plus loin imposerait une compilation Rust depuis les sources, hors périmètre, et les mêmes sources déconseillent la rétrogradation.
- Aucun verrou, aucune image DVC et aucune fonction n'ont été modifiés ; le fonctionnement et la restauration DVC restent ceux qualifiés en L16.5 et DEP.3B (aucun changement à retester).
- Risque propre au projet (hypothèse, à confirmer) : `orjson` sérialise des métadonnées internes de DVC (`dvc-data`, `sqltrie`) dans un outil qui s'exécute localement sur des jeux de données contrôlés, sans écoute réseau ; je n'ai pas audité les chemins de code de DVC qui l'appellent.
- **Proposition d'exception, non appliquée** (à approuver ; fichier `tools/security/trivy_exceptions.json`) :

```json
{
  "id": "CVE-2026-120506",
  "package": "orjson",
  "scope": "DVC tool environment (services/ms03-data-engineering/dvc-tool) and the studio workbench image that copies it",
  "status": "no fixed upstream version at the date of review",
  "justification": "orjson 3.13.0 is pulled by dvc-data and sqltrie; it serialises DVC internal metadata in a tool that runs locally on controlled datasets and listens on no network port. No fixed release exists.",
  "compensating_measures": "Non-root user, read-only filesystem, cap_drop ALL, internal Docker network, no untrusted JSON given to the DVC tool.",
  "added": "2026-12-31",
  "expires": "2027-03-31",
  "review": "At expiry: check for a fixed orjson; if released, relock and delete this entry."
}
```

  `CVE-2026-120505` n'apparaît pas aujourd'hui comme CRITICAL dans la base Trivy locale ; le même traitement s'appliquerait s'il apparaissait.

## T3 — Reconstruction

- **MS02** : `net16` contient déjà `pyarrow 26.0.1` ; aucune reconstruction nécessaire. Scan : 2 CRITICAL, les deux Debian approuvées ; **la politique passe**.
- **Workbench** : candidat `vq360-studio-workbench:net18` (identifiant `e6c1d2be689f`) construit depuis les fichiers suivis sur les images parentes déjà en production (`vq360-ms02:net16`, `visionquality360-data-engineering:net11`, `vq360-ms03-dvc:net12`, `vq360-ms04-registry:net11`) ; le tag `net7` n'est pas modifié.
- Qualification en isolation (conteneur sans réseau, système de fichiers en lecture seule) : `pyarrow 26.0.1`, aller-retour Parquet avec compression Brotli réussi, `api.create_app` charge les 9 routes, `dvc 3.67.1`. Identique à `net7`, hormis la version de `pyarrow`.

## T4 — CRITICAL des images tierces

| Image | Qui l'utilise | CRITICAL | Correctif disponible | Exposition et contrainte |
|---|---|---|---|---|
| MinIO `vq360-ms03-minio:l05` (compilé depuis la version `RELEASE.2025-10-15`, Go 1.24.8) | stockage de MS03, réseau interne | 9 : Debian (2 approuvées), Go `crypto/tls` `CVE-2025-68121` (corrigé en Go 1.24.13), `grpc` 1.72.0 (1.79.3), `amqp091-go` ×3 (1.13.0), `minio` `CVE-2026-33322` (OIDC) et `CVE-2026-33419` (LDAP) **sans correctif** | partiel : recompiler avec un Go récent et des dépendances relevées | OIDC et LDAP non configurés, console désactivée (`MINIO_BROWSER=off`), pas de notification RabbitMQ ; mais corriger gRPC et `amqp091-go` exige de modifier les dépendances du code amont : migration à qualifier, non faite |
| cAdvisor `v0.55.1` (profil d'observabilité optionnel) | collecte de métriques | 4 : Go `crypto/tls`, `grpc`, OpenSSL (`libssl3`, `libcrypto3` : 3.5.6-r0) | oui : cAdvisor `0.56.x` et `0.57.0` existent ; l'image `gcr.io` est restée en `0.55.1` | profil optionnel, port local ; changer de registre (GHCR, étiquettes `v…`) et de version est une migration à qualifier ([versions](https://newreleases.io/project/github/google/cadvisor/release/v0.57.0)) |
| `postgres:15-alpine` et `postgres:16-alpine` | **CVAT et VarPath AI, pas VisionQuality** | 1 chacun : `gosu` (Go `crypto/tls`) | image amont plus récente | hors périmètre du projet ; non modifié |
| **`postgres:17-bookworm`** | **MS03 et MS07 (pile principale) et le nouveau job CI** | 4, dont 2 approuvées ; **`CVE-2026-6653` (`libxml2`, sans correctif) non approuvée** et **`gosu` `CVE-2025-68121` corrigeable** | une image plus récente existe chez l'éditeur (étiquette republiée le 2026-12-19, contre le 2026-11-24 en local) ; **son scan n'a pas pu être fait** (téléchargement bloqué) | constat nouveau, jamais scanné avant : non couvert par la barrière CI, qui ne scanne que les images construites par le projet |

Aucune migration majeure, aucune mise à jour d'image dans la pile, politique Trivy inchangée.

## T5 — Scans et politique bloquante

Trivy 0.67.2 (base en cache) et `tools/ci/trivy_policy.py` :

| Image | CRITICAL | Résultat |
|---|---|---|
| `vq360-ms02:net16` (déployée) | 2 (Debian, approuvées) | **passe** |
| `vq360-studio-workbench:net18` (candidat) | 3 | **bloquée** par `orjson` `CVE-2026-120506` seulement ; `pyarrow` corrigé |
| `postgres:17-bookworm` (utilisée) | 4 | **bloquée** par `libxml2` `CVE-2026-6653` et `gosu` `CVE-2025-68121` |

Aucun déploiement n'a eu lieu, donc aucun rollback à exercer : le candidat ne remplit pas les conditions. Le déploiement du workbench `net18` se fera en une opération après votre décision sur `orjson` (changement de tag du seul workbench dans le lanceur, sauvegarde, rollback vers `net7`).

## T6 — Non-régression (pile principale, inchangée)

`l15c_stack.py check` ok · 24 conteneurs sains · 11 cibles Prometheus sur 11 · 35 fichiers gelés identiques · 150 scores identiques aux références (Bottle 42, Metal Nut 44, Screw 64). Tests ciblés (`tools/ci/tests`, `deploy/tests`, `tools/security/tests`) réussis sur le dossier de livraison régénéré.

## Décisions qui vous reviennent

1. **`orjson`** : approuver l'exception ci-dessus (échéance 2027-03-31), ou attendre une version corrigée. Sans exception, le job `images` ne couvre pas le workbench mais le scan de l'arbre (`dvc-tool/uv.lock`) échouera.
2. **`postgres:17-bookworm`** : approuver (ou refuser) une exception pour `libxml2 CVE-2026-6653` après vérification de l'image plus récente, et décider de la mise à jour de l'image de MS03 et MS07 (mineure, même version majeure 17), à qualifier avant tout déploiement.
3. Après la décision 1 : déploiement du workbench `net18` avec sauvegarde et rollback.
4. MinIO et cAdvisor : accepter le risque résiduel documenté (réseau interne, fonctions concernées désactivées) ou planifier une migration qualifiée.
