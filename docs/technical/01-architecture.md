# 1. Architecture réellement implémentée

Périmètre : ce qui tourne dans la pile principale du poste de l'auteur (Windows 11, Docker Desktop, CPU) à l'état gelé du 2026-12-31, plus les profils livrés dans le dépôt. Légende des statuts : voir [l'index](README.md#légende-des-statuts).

## Vue d'ensemble

```mermaid
flowchart LR
    U[Utilisateur] -->|HTTPS, CA local| G[Passerelle nginx du portail]
    G --> P[Portail React]
    G --> MS01 & MS03 & MS04 & MS05 & MS06 & MS02
    P -->|atelier de données et ML| W[Studio workbench]
    MS01 -->|image, identité de service| MS02
    MS02 -->|résolution du modèle| MS04
    MS01 & MS02 & MS03 & MS04 & MS05 & MS06 -. JWKS et introspection .-> MS07[(MS07 + PostgreSQL)]
    MS06 -->|Tool Calling, lecture seule| MS01 & MS04
    MS06 --> O[Ollama sur l'hôte]
    MS05 -->|faits anonymes| MS01
    MS03 --> PG[(PostgreSQL)] & S3[(MinIO)]
    MS04 --> ML[(MLflow + SQLite)]
    PR[Prometheus] -. scrape authentifié .-> MS01 & MS02 & MS03 & MS04 & MS05 & MS06 & MS07
    PR --> AM[Alertmanager] & GR[Grafana]
```

## Composants (24 conteneurs de la pile principale)

| Groupe | Conteneurs | Rôle |
|---|---|---|
| Passerelle | `gateway` | Nginx TLS 1.2/1.3, liste blanche de routes, limitation de débit, CA local |
| Portail | `portal-frontend`, `portal-studio` | Interface React/TypeScript ; atelier de données et de ML (service Python) |
| MS01 | `ms01-inspections`, `ms01-data`, `ms01-gateway` | Inspections, revue humaine, sessions vidéo, export d'annotations ; passerelle propre |
| MS02 | `ms02-api` | Inférence CPU (PatchCore, détecteur YOLO26n OpenVINO), flux WebSocket |
| MS03 | `ms03-api`, `ms03-db`, `ms03-object-storage` | Catalogue, publication ; PostgreSQL ; MinIO |
| MS04 | `ms04-registry-api`, `ms04-track-mlflow` | Registre gouverné ; MLflow Tracking et Model Registry |
| MS05 | `ms05-api`, `ms05-worker`, `ms05-prefect` | KPI, dérive, alertes, qualité prédictive expérimentale ; Prefect |
| MS06 | `ms06-assistant` | Assistant multimodal (Ollama à l'extérieur du cluster Docker) |
| MS07 | `ms07-api`, `ms07-authority`, `ms07-db` | Authentification ; autorité de jetons internes ; PostgreSQL |
| Observabilité | `obs-prometheus`, `obs-alertmanager`, `obs-grafana`, `obs-cadvisor`, `obs-alert-sink` | Profil optionnel, actif dans la pile principale |

Lanceur de la pile principale : `services/visionquality-frontend/deploy/l15c_stack.py` (`up`, `check`, `stop`). Lanceur portable pour un clone vierge : `deploy/vq360.py` (profils `demo` et `full`, voir le [README](../../README.md)).

## Stockage et persistance

| Service | Moteur | Contenu |
|---|---|---|
| MS01 | SQLite (mode WAL), volume dédié | inspections, images, revues, sessions et événements vidéo |
| MS03 | PostgreSQL 17 (9 tables) et MinIO (bucket `ms03-publications`) | catalogue, versions, publications, objets, opérations |
| MS04 | MLflow (SQLite + volume d'artefacts) et SQLite de gouvernance | expériences, versions de modèles ; approbations et historique de déploiement |
| MS05 | SQLite, Prefect (home persistant) | faits agrégés, rapports, alertes, historique des cycles |
| MS06 | SQLite, volume dédié | conversations privées et tours |
| MS07 | PostgreSQL 17 (migrations Alembic 0001 à 0005) | comptes, sessions, clés API, identités techniques, événements de sécurité |
| Workbench | volume d'état | état de l'atelier Data Studio / ML Studio |

## Réseaux et exposition

- Tous les ports publiés le sont sur la boucle locale (`127.0.0.1`) ; le portail principal répond sur `https://127.0.0.1:9543/`.
- Les bases PostgreSQL des MS03 et MS07 ne publient aucun port et ne sont que sur des réseaux Docker internes `database`.
- Un réseau d'authentification interne relie les services à MS07 (JWKS, introspection, identités techniques).
- Les chemins exposés par les passerelles sont une liste blanche explicite ; les points `/metrics` exigent un jeton de scrape.
- TLS : autorité de certification **locale** (noms limités à `localhost`), générée par le lanceur ; les navigateurs doivent la faire approuver (retrait documenté).

## Authentification (résumé ; détail au [chapitre 7](07-securite-infrastructure.md))

MS07 signe des JWT RS256 liés à une audience (une par service, par exemple `vq360-ms04`), publie ses clés sur `/.well-known/jwks.json` et impose six rôles humains. Chaque service valide signature, émetteur, audience et expiration avec le paquet partagé `packages/vq360-jwt-contract`.

## Versions déployées de la pile principale (état gelé)

| Composant | Étiquette |
|---|---|
| Portail | `net17` |
| MS02, MS06 | `net16` |
| MS05 | `net13` |
| MS07 | `net12` |
| MS01, MS03, registre MS04 | `net11` |
| MS04 Tracking | `net7` |
| MinIO | `l05` (construite depuis `RELEASE.2025-10-15`) |
| Workbench | `net18` (pyarrow 26.0.1 ; retour arrière possible vers `net7`) |

Les étiquettes précédentes sont conservées pour le retour arrière (`docs/refactoring/` : un rapport de migration par étape).

## Ce qui n'existe pas

Pas de haute disponibilité, pas de cluster multi-nœuds, pas d'Ingress, pas de cloud, pas d'accélérateur GPU. Le profil Kubernetes complet est écrit mais non qualifié (chapitre 7).
