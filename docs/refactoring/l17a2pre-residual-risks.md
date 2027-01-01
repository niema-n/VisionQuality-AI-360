# L17.A.2-pre — Clôture des risques résiduels

Base : `21b56e85`. Aucun push, aucun dépôt distant, aucun entraînement, aucun changement de modèle, de seuil ou de catégorie.

## Verdicts

| Tâche | Verdict |
|---|---|
| T1 Exception `orjson` CVE-2026-120506 | **GO** : appliquée, limitée au composant et au périmètre (échéance 2027-03-31) |
| T2 Exception `libxml2` CVE-2026-6653 | **GO** : appliquée après analyse d'exposition (échéance 2027-03-31) |
| T3 Workbench `net18` | **GO** : sauvegarde, déploiement, rollback réel vers `net7`, restauration de `net18` |
| T4 Image PostgreSQL corrigée | **NO-GO (téléchargement bloqué)** : image actuelle conservée |
| T5 MinIO et cAdvisor | **GO documentaire** : risques et mesures compensatoires ci-dessous, aucune migration |
| T6 Politique Trivy et non-régression | **GO** |
| Chaîne de sécurité entièrement verte | **NON** : `gosu` CVE-2025-68121 (corrigeable) reste bloquant dans `postgres:17-bookworm`, non exempté |

## T1 et T2 — exceptions

Entrées dans `tools/security/trivy_exceptions.json`, expiration 2027-03-31 (90 jours) :

- `orjson` CVE-2026-120506 : environnement de l'outil DVC et image du workbench qui le copie (`applies_to`: `dvc-tool/uv.lock`, `ms03-dvc`, `studio-workbench`). Aucune version corrigée n'existe en amont ; chaîne `dvc → dvc-data`, `sqltrie → orjson 3.13.0`.
- `libxml2` CVE-2026-6653 : uniquement `postgres:17-bookworm` (MS03 et MS07). Exposition : le défaut n'est atteignable que par un XML forgé passé aux fonctions XML SQL de PostgreSQL ; le code et les migrations n'utilisent aucun type ni fonction XML, les conteneurs de base ne publient aucun port et ne sont que sur des réseaux internes. Impact : disponibilité uniquement.
- **`gosu` CVE-2025-68121 n'est pas exempté** : il est corrigeable (Go 1.24.13 ou 1.25.7).

`tools/ci/trivy_policy.py` gère désormais `applies_to` : une exception ne couvre que les composants nommés ; ailleurs, le même CVE reste bloquant. Test ajouté. Rejeu de la politique sur les rapports existants : workbench `net18` et MS02 `net16` passent ; `postgres:17-bookworm` échoue sur `gosu` seulement.

## T3 — workbench `net18`

- Sauvegarde du volume d'état `vq360-l15b-verify-portal_studio` (archive 41,6 Mo, SHA-256 `2adc3f65…44cd`) ; tag précédent exact `vq360-studio-workbench:net7` (id `51653a67fab9`) conservé.
- `l15c_stack.py` : le workbench a son propre tag (`L15C_WORKBENCH_TAG`, défaut `net18`) ; retour arrière : `L15C_WORKBENCH_TAG=net7`.
- Déployé : `net18` sain, `pyarrow 26.0.1`, aller-retour Parquet/Brotli valide. Rollback réel : `net7` sain, `pyarrow 23.0.1`. Restauration : `net18` sain, `pyarrow 26.0.1`.

## T4 — PostgreSQL corrigée

Le digest officiel plus récent (`sha256:b05ed042…3da3b8`, publié le 2026-12-19) n'a pas pu être téléchargé : plusieurs tentatives successives ont progressé sur des couches sans jamais finir l'image (réseau du poste). Recherche arrêtée comme demandé. L'image `postgres:17-bookworm` locale (id `1eff563f…`) est conservée ; le tag local n'a pas bougé. Le CRITICAL `gosu` reste donc ouvert ; l'image n'est pas scannée par le job `images` de la CI (tierce).

## T5 — risques résiduels

**MinIO** (`vq360-ms03-minio:l05`, base `RELEASE.2025-10-15`) : 9 CRITICAL (Debian ×2, stdlib Go CVE-2025-68121, `grpc` 1.72.0, `amqp091-go` ×3, MinIO CVE-2026-33322 OIDC et CVE-2026-33419 LDAP sans correctif). Mesures compensatoires : OIDC, LDAP et RabbitMQ non configurés, console désactivée (`MINIO_BROWSER=off`), réseau interne sans port publié, identifiants techniques dédiés. Migration future : reconstruire avec Go ≥ 1.24.13 et `grpc`/`amqp091-go` relevés, qualifier en pile isolée. Aucune exception globale.

**cAdvisor** (`v0.55.1`, profil d'observabilité optionnel, épinglé par digest) : 4 CRITICAL (stdlib Go, `grpc`, `libssl3`/`libcrypto3` 3.5.4 → 3.5.6). Mesures : profil optionnel, port lié à la machine locale, aucune donnée métier. Migration future : version ≥ 0.56 quand l'image du registre le permet.

Ces deux images ne sont pas exemptées : elles sont tierces, hors du job `images`, et leurs CRITICAL restent visibles dans les rapports.

## T6 — contrôles

`check` ok ; 24 conteneurs sains ; 11 cibles Prometheus sur 11 ; 35 fichiers gelés identiques ; 150 scores identiques (bottle 42, metal_nut 44, screw 64) ; `pytest tools/ci/tests/test_trivy_policy.py` : 10 réussis ; `ruff` propre sur `tools/ci`.

## Décisions restantes

1. Obtenir `postgres:17-bookworm` corrigé (réseau meilleur), le qualifier, puis relancer la politique : sans cela, `gosu` bloque la CI sur le premier run.
2. Adresse noreply GitHub (à récupérer avec votre accord) et publication : attendre votre autorisation.
