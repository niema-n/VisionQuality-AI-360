# 9. UML et modélisation

Diagrammes de soutenance, écrits en [Mermaid](https://mermaid.js.org/) (rendus par GitHub et VS Code). Ils décrivent **ce qui est implémenté**, extrait du code, des migrations et des chapitres précédents. Les statuts (opérationnel, expérimental, non qualifié) sont ceux de l'[index](README.md#légende-des-statuts).

Les sources sont dans [`docs/uml/`](../uml/README.md) (un fichier `.mmd` par diagramme, avec exports SVG et PNG pour le rapport et le diaporama) ; ce chapitre en reprend les blocs et `tools/docs/uml_tool.py check` détecte tout écart.

Conventions : Mermaid n'a pas de type « cas d'utilisation » ni « déploiement » natifs ; ces deux diagrammes sont dessinés avec des graphes (`flowchart`) en suivant la notation UML (acteurs, ellipses, nœuds). Les diagrammes de classes et d'entités-associations sont **simplifiés** : seules les colonnes qui portent une règle métier sont listées.

| Diagramme | Section |
|---|---|
| Cas d'utilisation par rôle, matrice des permissions | 9.1 |
| Composants, vue d'ensemble, Data Engineering et MLOps | 9.2 |
| Déploiement Docker actuel et qualification Kubernetes historique | 9.3 |
| Séquences : connexion, inspection, flux vidéo, promotion et retour arrière, revue humaine, publication de données, assistant | 9.4 |
| Classes (authentification, domaine métier) et automates à états | 9.5 |
| Modèles de données (six magasins) | 9.6 |
| Activités : inspection d'une image, routage multi-objets | 9.7 |
| Chemins d'authentification et permissions de l'assistant, couverture des routes | 9.8 |
| Limites de la modélisation | 9.9 |

## 9.1 Cas d'utilisation

Six rôles humains (MS07). Les permissions viennent des migrations Alembic 0001 à 0004 de `ms07_authentication`.

<!-- uml:cas-utilisation/01-roles-et-permissions -->
```mermaid
flowchart LR
    OP([Opérateur])
    QM([Responsable qualité])
    DE([Ingénieur données])
    ML([Ingénieur ML])
    AD([Administrateur])
    VW([Lecteur])

    subgraph INS["Inspection (MS01, MS02)"]
        U1(["Analyser une image"])
        U2(["Lancer un flux vidéo"])
        U3(["Consulter l'historique"])
        U4(["Revoir une inspection"])
        U5(["Exporter les annotations"])
    end
    subgraph DAT["Données (MS03)"]
        U6(["Consulter le catalogue"])
        U7(["Publier une version"])
    end
    subgraph MOD["Modèles (MS04)"]
        U8(["Consulter les modèles"])
        U9(["Approuver ou retirer"])
        U10(["Sélectionner le déploiement"])
    end
    subgraph QUA["Qualité (MS05)"]
        U11(["Consulter KPI et dérive"])
        U12(["Acquitter une alerte"])
    end
    subgraph ADM["Administration (MS07)"]
        U13(["Gérer comptes, sessions, clés API"])
    end

    OP --> U1 & U2 & U3
    VW --> U3
    QM --> U3 & U4 & U5 & U8 & U9 & U11 & U12
    DE --> U6 & U7
    ML --> U6 & U8 & U11
    AD --> U1 & U2 & U3 & U4 & U5 & U6 & U7 & U8 & U9 & U10 & U11 & U12 & U13
```
<!-- /uml -->

| Permission | Administrateur | Responsable qualité | Opérateur | Ingénieur données | Ingénieur ML | Lecteur |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `inspections:create` | x | | x | | | |
| `inspections:read` | x | x | x | | | x |
| `inspections:review`, `inspections:export` | x | x | | | | |
| `diagnostics:create` | x | x | | | | |
| `diagnostics:read` | x | x | x | | | |
| `datasets:read` | x | | | x | x | |
| `datasets:write` | x | | | x | | |
| `models:read` | x | x | | | x | |
| `models:write` | x | | | | x | |
| `models:publish` (approuver, retirer) | x | x | | | | |
| `models:deploy` (sélectionner, retour arrière) | x | | | | | |
| `quality:read` | x | x | | | x | |
| `quality:manage` (acquitter) | x | x | | | | |
| `users:manage`, `users:read`, `roles:manage`, `audit:read` | x | | | | | |

Remarques : l'assistant MS06 a **ses propres permissions** `diagnostics:read` (administrateur, responsable qualité, opérateur) et `diagnostics:create` (administrateur, responsable qualité), réservées aux utilisateurs ; elles ne figurent pas dans la matrice ci-dessus car elles ne donnent accès à aucun autre service. Ses outils de lecture appellent MS01 à MS05 avec des jetons délégués de l'utilisateur, revérifiés par chaque service (voir 9.4.7 et 9.8). Les **identités techniques** (services, clés API) ne sont pas des rôles humains : ce sont des comptes de type service avec audience et portées (`accounts.kind`, `service_scopes`, table `api_keys`). L'approbation et la sélection d'un modèle exigent deux humains distincts.

## 9.2 Diagramme de composants

<!-- uml:architecture/01-composants -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 50, "nodeSpacing": 18, "padding": 6}}}%%
flowchart TB
    subgraph CLIENT["Poste utilisateur"]
        NAV["Navigateur, CA local approuvée"]
    end
    subgraph EDGE["Passerelle nginx TLS 1.2 et 1.3"]
        GW["Liste blanche de routes et limitation de débit"]
    end
    subgraph UI["Portail"]
        FE["Portail React et TypeScript"]
        ST["Workbench Data Studio et ML Studio"]
    end
    subgraph SVC["Sept microservices FastAPI"]
        MS01["MS01 Inspection"]
        MS02["MS02 Computer Vision"]
        MS03["MS03 Data Engineering"]
        MS04["MS04 ML Lifecycle"]
        MS05["MS05 Quality Intelligence"]
        MS06["MS06 Assistant"]
        MS07["MS07 Authentication"]
    end
    subgraph LIB["Bibliothèques partagées"]
        JWT["vq360-jwt-contract, utilisé par les sept services"]
        ANO["Anomalib 2.9.0 externe, OpenVINO et ByteTrack"]
    end
    subgraph STO["Magasins"]
        SQ[("SQLite : MS01, MS04, MS05, MS06")]
        PG[("PostgreSQL 17 : MS03, MS07")]
        MI[("MinIO")]
        ML[("MLflow Tracking et Registry")]
    end
    subgraph OBS["Observabilité, profil optionnel"]
        PRO["Prometheus"]
        ALM["Alertmanager"]
        GRA["Grafana"]
    end
    OLL["Ollama hôte : Qwen3-VL 2B"]

    NAV --> GW --> FE
    FE --> ST
    GW --> MS01 & MS03 & MS04 & MS05 & MS06 & MS02
    MS01 -->|"inférence, identité de service"| MS02
    MS02 -->|"résolution du modèle"| MS04
    MS01 -->|"validation du résultat"| MS04
    MS05 -->|"faits anonymes"| MS01
    MS06 -->|"Tool Calling lecture seule, jetons délégués"| MS01
    MS06 --> MS02 & MS03 & MS04 & MS05
    MS06 --> OLL
    MS02 -.-> ANO
    MS03 --> PG & MI
    MS04 --> ML & SQ
    MS01 & MS05 & MS06 --> SQ
    MS07 --> PG
    MS01 -.->|"JWKS et introspection"| MS07
    MS02 & MS03 & MS04 & MS05 & MS06 -.-> MS07
    PRO -.->|"scrape authentifié des sept services"| SVC
    PRO --> ALM & GRA
```
<!-- /uml -->

Interfaces principales : REST JSON sur HTTPS (contrats OpenAPI servis par chaque service), WebSocket `/v1/live` et `/v1/live/tracking` (MS02), JWKS `/.well-known/jwks.json` (MS07), `/metrics` protégé par jeton de scrape.

### 9.2.1 Vue d'ensemble

Les couches d'accès, de services, de données et transverses, avec le statut de chaque composant (opérationnel, expérimental, NO-GO scientifique).

<!-- uml:architecture/02-vue-globale -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 45, "nodeSpacing": 15, "padding": 6}}}%%
flowchart TB
    subgraph ACC["Accès"]
        U["Six rôles : admin, quality_manager, operator, data_engineer, ml_engineer, viewer"]
        NAV["Navigateur, TLS strict"]
        GW["Passerelle nginx : liste blanche de routes, limitation de débit"]
        FE["Portail React, 11 pages, Data Studio et ML Studio"]
    end
    subgraph MET["Sept microservices FastAPI"]
        MS07["MS07 Authentication : JWT RS256, RBAC, clés d'API, audit, JWKS et introspection pour les six autres (opérationnel)"]
        MS01["MS01 Inspection : inspections, revue humaine, vidéo persistée (opérationnel)"]
        subgraph MS02["MS02 Computer Vision"]
            PC["PatchCore Bottle et Metal Nut (expérimental)"]
            SC["PatchCore Screw (NO-GO, revue humaine obligatoire)"]
            YO["Détecteur YOLO26n OpenVINO (expérimental)"]
            RT["Routage avec abstention : Bolt et Washer s'abstiennent"]
        end
        MS03["MS03 Data Engineering : Bronze, Silver, Gold, catalogue (opérationnel)"]
        MS04["MS04 ML Lifecycle : MLflow, registre, gouvernance (opérationnel, aucun modèle promu)"]
        subgraph MS05["MS05 Quality Intelligence"]
            KP["KPI, dérive, évaluation sur labels, alertes (opérationnel)"]
            PR["Qualité prédictive, données synthétiques (NO-GO exploratoire)"]
        end
        MS06["MS06 Assistant : Qwen3-VL 2B, Tool Calling en lecture seule (opérationnel)"]
    end
    subgraph DAT["Données"]
        SQ[("SQLite : MS01, MS04, MS05, MS06")]
        PG[("PostgreSQL 17 : MS03, MS07")]
        MI[("MinIO : objets des jeux de données")]
    end
    subgraph TRV["Transverse"]
        OBS["Prometheus, Alertmanager, Grafana (profil optionnel)"]
        CI["GitHub Actions : validation seule, aucun déploiement"]
    end
    U --> NAV --> GW --> FE
    GW -->|"routes autorisées"| MET
    MS01 --> MS02
    MS02 --> MS04
    MS05 -->|"faits anonymes"| MS01
    MS06 -->|"lecture seule, jetons délégués, MS01 à MS05"| MS01
    MS01 & MS04 & MS05 & MS06 --> SQ
    MS03 & MS07 --> PG
    MS03 --> MI
    OBS -.->|"scrape authentifié des sept services"| MET
    classDef ok fill:#e6f4ea,stroke:#1e7e34,color:#0b2e13
    classDef exp fill:#fff4e0,stroke:#b26a00,color:#3d2500,stroke-dasharray:5 3
    classDef nogo fill:#fde8e8,stroke:#b42318,color:#4a0d08,stroke-dasharray:2 3
    class MS07,MS01,MS03,MS04,MS06,KP ok
    class PC,YO,RT exp
    class SC,PR nogo
```
<!-- /uml -->

### 9.2.2 Data Engineering et MLOps

De la donnée brute à la décision humaine sur le modèle. Le détecteur YOLO26n et les modèles d'anomalie sont expérimentaux ; aucune étape n'automatise une promotion.

<!-- uml:architecture/03-data-engineering-mlops -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 25, "nodeSpacing": 15, "padding": 6}}}%%
flowchart TB
    subgraph DATA["Data Engineering (MS03)"]
        SRC["Sources : MVTec AD, Mendeley, Roboflow, Edge Impulse, synthetic-disc"]
        AUD["ms03-audit : inventaire, contrôles des masques"]
        BRZ["Bronze : manifestes Parquet, SHA-256"]
        SIL["Silver : schémas Pandera, quarantaine"]
        GLD["Gold : partitions train, validation, test, sans doublon ni fuite"]
        DVC["Remote DVC : restauration octet pour octet"]
        PUB["Publication HTTPS : datasets:write, idempotente"]
        PG[("PostgreSQL : versions, publications, opérations")]
        MIN[("MinIO : objets adressés par SHA-256")]
        CAT["Catalogue et Data Studio : datasets:read"]
    end
    subgraph TRAIN["Entraînement hors ligne, CPU"]
        ANO["Anomalib : PatchCore, PaDiM"]
        YOL["YOLO26n, 10 époques (expérimental)"]
    end
    subgraph MLOPS["MLOps (MS04)"]
        TRK["MLflow Tracking : paramètres, métriques, artefacts"]
        REG["Registre : 9 versions, SHA-256 des poids"]
        GOV["Gouvernance : approbation, sélection, retour arrière, retrait"]
        RES["Résolution par environnement et produit"]
    end
    subgraph RUN["Exploitation"]
        M2["MS02 : vérifie le SHA-256, inférence PatchCore ou OpenVINO"]
        M1["MS01 : inspections et revue humaine"]
        M5["MS05 : dérive Evidently, évaluation sur labels, alertes, Prefect"]
        PRE["Modèles prédictifs, données synthétiques (NO-GO)"]
        OBS["Prometheus et Grafana"]
    end
    DEC["Décision humaine : réentraîner, retirer, revenir en arrière"]
    SRC --> AUD --> BRZ --> SIL --> GLD --> DVC
    GLD --> PUB
    PUB --> PG & MIN
    PG --> CAT
    GLD --> ANO & YOL
    ANO --> TRK
    YOL --> TRK
    TRK --> REG --> GOV --> RES --> M2
    YOL -.->|"poids OpenVINO, SHA-256 vérifié, hors registre"| M2
    M2 --> M1
    M1 -->|"verdicts humains définitifs"| M5
    PRE -.->|"lecture exploratoire"| M5
    M5 -->|"alerte, aucune action automatique"| DEC
    DEC -.-> GOV
    OBS -.-> M1 & M2 & M5
    classDef ok fill:#e6f4ea,stroke:#1e7e34,color:#0b2e13
    classDef exp fill:#fff4e0,stroke:#b26a00,color:#3d2500,stroke-dasharray:5 3
    classDef nogo fill:#fde8e8,stroke:#b42318,color:#4a0d08,stroke-dasharray:2 3
    class YOL exp
    class PRE nogo
```
<!-- /uml -->

## 9.3 Diagrammes de déploiement

### 9.3.1 Pile Docker actuelle

Seule la pile Docker est le déploiement actuel de l'auteur.

<!-- uml:deploiement/01-docker-pile-principale -->
```mermaid
flowchart TB
    subgraph DD["Docker Desktop (WSL2) sur poste Windows 11, CPU seul : 24 conteneurs permanents sains, ports publiés sur 127.0.0.1"]
        subgraph RES1["Réseau passerelle"]
            GWN["gateway : nginx TLS, https://127.0.0.1:9543"]
            PF["portal-frontend, net17"]
            PS["portal-studio : workbench Data Studio et ML Studio, net18"]
        end
        subgraph RES2["Réseaux de services"]
            S1["MS01 : inspections, data, gateway (net11)"]
            S2["MS02 : ms02-api (net16)"]
            S3["MS03 : api, db, object-storage (net11), publisher HTTPS optionnel"]
            S4["MS04 : registry-api (net11), track-mlflow (net7)"]
            S5["MS05 : api, worker, prefect (net13)"]
            S6["MS06 : ms06-assistant (net16)"]
            S7["MS07 : api, authority, db (net12)"]
        end
        subgraph RES3["Réseaux database internes, sans port publié"]
            DB7[("PostgreSQL 17 de MS07")]
            DB3[("PostgreSQL 17 de MS03")]
        end
        subgraph RES4["Profil optionnel d'observabilité"]
            OB["prometheus, alertmanager, grafana, cadvisor, alert-sink"]
        end
    end
    OLH["Ollama natif Windows : qwen3-vl:2b-instruct"]
    VOL[("Volumes Docker nommés : états, bases SQLite, MinIO")]
    GWN --> PF & PS
    GWN -->|"routes autorisées vers MS01 à MS06"| RES2
    S3 --> DB3
    S7 --> DB7
    S6 --> OLH
    OB -.->|"scrape authentifié des sept services"| RES2
    RES2 -.-> VOL
    S7 ~~~ S6 ~~~ S5 ~~~ S4 ~~~ S3 ~~~ S2 ~~~ S1
```
<!-- /uml -->

- 24 conteneurs permanents sains dans la pile principale ; tous les ports publiés sont sur `127.0.0.1` ; le portail répond sur `https://127.0.0.1:9543/`.
- Les étiquettes vont de `net7` (suivi MLflow) à `net17` (portail), puis `net18` pour le poste de travail de données (chapitre 7.3).
- GitHub Actions n'a exécuté que des validations (tests, analyses de sécurité, smoke Docker) : **aucun déploiement automatique**.

### 9.3.2 Qualification Kubernetes (historique)

Le **cluster kind** est un environnement de qualification jetable, créé puis détruit par Terraform. Ses manifestes référencent les images `net11` et `net12` ; les images `net13` à `net17`, Prometheus, Grafana, un Ingress, plusieurs nœuds et la haute disponibilité n'y ont **pas** été qualifiés, et le profil complet n'est qualifié que partiellement. Ce n'est ni la pile de l'auteur ni un déploiement en production.

<!-- uml:deploiement/02-kubernetes-qualification -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 40, "nodeSpacing": 25, "padding": 12}}}%%
flowchart TB
    subgraph TF["Terraform 1.17.3, fournisseurs verrouillés"]
        TK["module kind-cluster"]
        TN["module platform-namespace"]
    end
    subgraph KUS["Kustomize 5.8.1 : chaîne des surcouches"]
        K0["base"] --> K1["light"]
        K0 --> K2["full = base + services/full"]
        K2 --> K3["full-assistant"]
        K3 --> K4["full-orchestration"]
        K4 --> K5["full-gateway"]
    end
    subgraph KIND["Cluster kind jetable, un nœud, détruit après chaque qualification (historique)"]
        NS["Namespace vq360 : ResourceQuota, LimitRange, NetworkPolicy default-deny, DNS autorisé"]
        LIGHT["Profil light : qualifié<br/>MS07 : StatefulSet PostgreSQL, Job de migration, Deployment API<br/>Portail : Deployment et Service"]
        FULL["Profil full : qualifié partiellement, images net11 et net12 seulement<br/>MS01, MS02, MS04 (registre et MLflow), MS05, MS06 : Deployment, Service, PVC<br/>MS03 : StatefulSet PostgreSQL, MinIO, Job de migration, publisher HTTPS, Job DVC<br/>MS07 : autorité HTTPS et 8 identités techniques"]
        SUR["Surcouches optionnelles, qualifiées séparément<br/>full-assistant : MS06 vers l'Ollama de l'hôte<br/>full-orchestration : serveur Prefect, worker, PVC prefect-home<br/>full-gateway : passerelle nginx TLS"]
    end
    HOTE["Ollama natif de l'hôte"]
    NQ["Non qualifié dans Kubernetes : images net13 à net17, Prometheus et Grafana, Ingress, multi-nœuds, haute disponibilité, rendu Chrome via Kubernetes"]
    NS --> LIGHT & FULL
    FULL --> SUR
    SUR --> HOTE
    TF -->|"crée et détruit"| KIND
    KUS -->|"kubectl apply -k, surcouche choisie"| KIND
    classDef ok fill:#e6f4ea,stroke:#1e7e34,color:#0b2e13
    classDef part fill:#fff4e0,stroke:#b26a00,color:#3d2500,stroke-dasharray:5 3
    classDef nogo fill:#fde8e8,stroke:#b42318,color:#4a0d08,stroke-dasharray:2 3
    class LIGHT ok
    class FULL,SUR part
    class NQ nogo
```
<!-- /uml -->

## 9.4 Diagrammes de séquence

### 9.4.1 Connexion et accès autorisé

<!-- uml:sequences/01-connexion-jwt -->
```mermaid
sequenceDiagram
    autonumber
    actor U as Utilisateur
    participant P as Portail
    participant G as Passerelle
    participant A as MS07 Authentication
    participant S as Service métier
    U->>P: identifiant et mot de passe
    P->>G: POST /v1/auth/login
    G->>A: POST /v1/auth/login
    A->>A: vérifie le hachage, la limite d'essais, ouvre une session
    A-->>P: jeton d'accès RS256 (300 s au plus) et jeton de rafraîchissement
    U->>P: action métier
    P->>G: requête avec Authorization Bearer
    G->>S: requête
    S->>S: valide signature, émetteur, audience, expiration via JWKS
    alt jeton valide et permission présente
        S-->>P: 200 résultat
    else jeton invalide ou expiré
        S-->>P: 401
    else permission absente
        S-->>P: 403
    end
    Note over P,A: Le rafraîchissement consomme un jeton à usage unique, la déconnexion révoque la session
```
<!-- /uml -->

### 9.4.2 Inspection d'une image

<!-- uml:sequences/02-inspection-image -->
```mermaid
sequenceDiagram
    autonumber
    actor O as Opérateur
    participant P as Portail
    participant M1 as MS01 Inspection
    participant A as MS07
    participant M2 as MS02 Computer Vision
    participant M4 as MS04 Registre
    O->>P: dépose une image PNG et choisit un produit
    P->>M1: POST /v1/inspections (permission inspections:create)
    M1->>A: POST /v1/auth/service-tokens (identité de service)
    A-->>M1: jeton de service, audience MS02
    M1->>M2: POST /v1/products/{produit}/analyses
    M2->>M4: GET /v1/resolution/{environnement}/{produit}
    M4-->>M2: identité, version et SHA-256 des poids
    M2->>M2: vérifie le SHA-256 des poids, inférence CPU PatchCore
    M2-->>M1: score brut, décision, carte de chaleur
    M1->>M4: valide que le modèle correspond à la version résolue
    M1->>M1: enregistre inspection, image, carte (idempotence par clé de requête)
    M1-->>P: 201 avec décision et statut de qualification
    Note over M1,M2: Screw répond toujours human_review_required. Une pièce détectée n'est jamais déclarée conforme.
```
<!-- /uml -->

### 9.4.3 Flux vidéo, suivi et révocation

<!-- uml:sequences/03-flux-video-suivi-revocation -->
```mermaid
sequenceDiagram
    autonumber
    actor O as Opérateur
    participant P as Portail
    participant M2 as MS02
    participant A as MS07
    participant M1 as MS01
    O->>P: démarre un flux, source simulation
    P->>A: demande un jeton neuf
    A-->>P: jeton court
    P->>M2: WebSocket /v1/live/tracking avec jeton (origine autorisée, inspections:create)
    loop à chaque image, cadence cible 8 images par seconde
        P->>M2: image
        M2->>M2: détecteur YOLO26n OpenVINO, ByteTrack, comptage
        M2-->>P: boîtes, identifiants de piste, événements, images abandonnées
        opt toutes les 2 s
            P->>A: renouvelle le jeton
            P->>M2: jeton neuf sur le flux
        end
    end
    alt session révoquée côté MS07
        M2--xP: coupure du flux en 4,1 à 4,2 s (code 4401)
    else arrêt normal
        P->>M2: fin de session
    end
    M2-->>P: identifiant de session fermée (16 caractères)
    P->>M1: POST /v1/video-sessions avec l'identifiant
    M1->>M2: GET /v1/video-sessions/{id} (identité de service)
    M2-->>M1: enregistrement avec chaîne de hachage
    M1->>M1: vérifie SHA-256, propriétaire, aucune conformité déclarée, portée expérimentale
    M1-->>P: 201 à la première persistance, 200 ensuite (idempotent)
    Note over M2,M1: Un client ne peut pas forger un enregistrement : MS01 le récupère lui-même chez MS02. Au plus 3 flux et 2 analyses simultanés, aucune file d'attente.
```
<!-- /uml -->

### 9.4.4 Approbation, sélection et retour arrière d'un modèle

<!-- uml:sequences/04-modele-approbation-retour-arriere -->
```mermaid
sequenceDiagram
    autonumber
    actor Q as Responsable qualité
    actor D as Administrateur
    participant R as MS04 Registre gouverné
    participant F as MLflow Registry
    participant M2 as MS02
    Q->>R: POST /v1/models/{id}/approvals avec motif (models:publish)
    R->>R: seule une version CANDIDATE devient APPROVED, historique
    D->>R: POST /v1/deployments/{env}/{produit} avec génération attendue (models:deploy)
    R->>R: refuse si même humain, contrôle optimiste sur la génération
    R-->>D: version APPROVED devient DEPLOYED
    M2->>R: GET /v1/resolution/{env}/{produit} (bail de 30 s renouvelé)
    R->>F: lit version et étiquettes
    R-->>M2: identité, version, SHA-256
    D->>R: POST /v1/deployments/{env}/{produit}/rollbacks
    R->>R: cible : déploiement précédent encore éligible
    R-->>D: nouvelle génération, version précédente DEPLOYED
    Note over M2,R: Si MS04 ou MLflow est indisponible après expiration du cache, MS02 échoue fermé.
```
<!-- /uml -->

### 9.4.5 Revue humaine, label validé et évaluation

<!-- uml:sequences/05-revue-labels-evaluation -->
```mermaid
sequenceDiagram
    autonumber
    actor Q as Responsable qualité
    participant M1 as MS01
    participant M5 as MS05 Quality Intelligence
    participant PF as Prefect
    Q->>M1: GET /v1/active-learning/candidates
    M1-->>Q: inspections à revoir
    Q->>M1: POST /v1/inspections/{id}/reviews (inspections:review)
    M1->>M1: verdict définitif defect, normal ou unresolved, révision incrémentée
    PF->>M5: déclenche un cycle
    M5->>M1: GET /v1/analytics/records (faits anonymes, sans image ni identité)
    M1-->>M5: enregistrements avec verdicts
    M5->>M5: dérive Evidently, matrice de confusion, précision, rappel, F1, FPR, couverture, abstentions
    alt dérive ou dégradation détectée
        M5->>M5: alerte persistante, automatic_action none
    end
    Q->>M5: POST /alerts/{id}/acknowledgements (quality:manage)
    Note over M5: MS05 ne réentraîne, ne promeut, ne déploie et n'annule jamais un modèle.
```
<!-- /uml -->

### 9.4.6 Publication d'un jeu de données

<!-- uml:sequences/06-publication-jeu-de-donnees -->
```mermaid
sequenceDiagram
    autonumber
    actor E as Ingénieur données
    participant P as Portail
    participant G as Passerelle
    participant PU as MS03 publisher HTTPS
    participant DB as PostgreSQL
    participant S3 as MinIO
    E->>P: choisit un jeu et une version, Publier (datasets:write)
    P->>G: POST /api/v1/catalogue/{id}/versions/{v}/publications
    G->>PU: requête, certificat vérifié
    PU->>DB: verrou consultatif par jeu de données
    alt publication déjà en cours
        PU-->>P: refus, publication déjà en cours
    end
    PU->>DB: enregistre publications, objets et références, contrôle d'immutabilité
    alt opération déjà à l'état ready
        PU-->>P: même opération, 0 objet renvoyé (idempotent)
    else première tentative ou reprise
        PU->>DB: opération transferring, tentatives plus un
        loop pour chaque objet
            PU->>S3: dépose l'objet et vérifie son SHA-256
        end
        alt transfert vérifié
            PU->>DB: ready_at des publications, opération ready, événement published
            PU-->>P: version publiée
        else échec
            PU->>DB: opération failed, reprise possible
            PU-->>P: erreur
        end
    end
    Note over G,PU: Sans publisher (profil optionnel) la route répond 503, fermée par défaut.
```
<!-- /uml -->

### 9.4.7 Consultation par l'assistant

<!-- uml:sequences/07-assistant-tool-calling -->
```mermaid
sequenceDiagram
    autonumber
    actor U as Utilisateur
    participant M6 as MS06 Assistant
    participant OL as Ollama
    participant S as Service en aval
    U->>M6: POST /v1/conversations/{id}/turns (question, image ou PDF), jeton d'audience diagnostics
    M6->>M6: vérifie diagnostics:create, puis les jetons délégués (même utilisateur, type utilisateur)
    M6->>OL: messages et schéma des seuls outils permis par les droits délégués
    OL-->>M6: appel d'outil (trois au plus par tour)
    M6->>M6: revérifie que l'outil est permis (audience et permission du jeton délégué)
    M6->>S: lecture seule avec le jeton délégué de l'utilisateur
    S-->>M6: JSON (le service revérifie audience et permission)
    M6->>OL: résultat de l'outil
    OL-->>M6: réponse
    M6->>M6: cite endpoint, date et SHA-256 du JSON, observations en hypothèses
    M6-->>U: réponse et citations (conversation privée, SQLite)
    Note over M6,S: MS01 inspections, MS02 modèles de vision et analyse éphémère, MS03 catalogue, MS04 registre, MS05 indicateurs et alertes
    Note over M6,OL: Refus et erreurs d'outil sont explicites. Les recommandations demandent une validation humaine.
```
<!-- /uml -->

## 9.5 Classes et automates à états

### 9.5.1 Authentification (MS07)

<!-- uml:classes/01-authentification -->
```mermaid
classDiagram
    class Role {
        +string name
    }
    class Permission {
        +string name
    }
    class Account {
        +uuid id
        +string username
        +string kind
        +string service_audience
        +json service_scopes
        +datetime disabled_at
    }
    class LoginSession {
        +uuid id
        +string audience
        +datetime expires_at
        +datetime revoked_at
    }
    class RefreshCredential {
        +string fingerprint
        +datetime consumed_at
    }
    class ApiKey {
        +uuid id
        +string prefix
        +string fingerprint
        +json scopes
        +datetime expires_at
        +datetime revoked_at
        +uuid rotated_from
    }
    class AuditEvent {
        +bigint id
        +string event
        +datetime at
    }
    Role "1" --> "*" Permission : accorde
    Account "*" --> "0..1" Role : humain
    Account "1" --> "*" LoginSession : ouvre
    LoginSession "1" --> "*" RefreshCredential : rotation
    Account "1" --> "*" ApiKey : identité technique
    Account "1" --> "*" AuditEvent : acteur
```
<!-- /uml -->

### 9.5.2 Cycle de vie d'une version de modèle (MS04)

<!-- uml:etats/01-version-de-modele -->
```mermaid
stateDiagram-v2
    [*] --> REGISTERED
    REGISTERED --> EVALUATED : évaluation liée
    EVALUATED --> CANDIDATE : alias candidate
    CANDIDATE --> APPROVED : approbation humaine avec motif
    APPROVED --> DEPLOYED : sélection par un humain distinct
    DEPLOYED --> APPROVED : remplacée ou retour arrière
    EVALUATED --> RETIRED : retrait
    CANDIDATE --> RETIRED : retrait
    APPROVED --> RETIRED : retrait
    DEPLOYED --> RETIRED : retrait, sélection effacée
    RETIRED --> [*]
```
<!-- /uml -->

Les transitions exactes sont celles du registre gouverné (`services/ms04-ml-lifecycle`, table `versions.status`). Aucun modèle n'est éligible à la production aujourd'hui.

### 9.5.3 Opération de publication (MS03) et alerte (MS05)

<!-- uml:etats/02-operation-de-publication -->
```mermaid
stateDiagram-v2
    direction LR
    [*] --> transferring
    transferring --> ready : transfert complet
    transferring --> failed : échec
    failed --> transferring : reprise, événement transfer_resumed
    ready --> [*]
```
<!-- /uml -->

<!-- uml:etats/03-alerte -->
```mermaid
stateDiagram-v2
    direction LR
    [*] --> open
    open --> acknowledged : acquittement quality:manage
    open --> resolved : condition disparue
    acknowledged --> resolved : condition disparue
    resolved --> [*]
```
<!-- /uml -->

L'index unique `alerts_active` garantit une seule alerte active (ouverte ou acquittée) par clé de déduplication.

### 9.5.4 Domaine métier

Les entités métier des services MS01 à MS05 et leurs relations ; les classes sont regroupées par service propriétaire.

<!-- uml:classes/02-domaine-metier -->
```mermaid
%%{init: {"class": {"nodeSpacing": 40, "rankSpacing": 60, "padding": 6}}}%%
classDiagram
    direction LR
    namespace MS04_Gouvernance {
        class Produit {
            +string code
            +string mode
            +string origine
        }
        class VersionModele {
            +string id
            +int version
            +string sha256
            +string statut
        }
        class Approbation {
            +string environnement
            +string acteur
            +string motif
        }
        class Deploiement {
            +string environnement
            +int generation
            +string acteur
        }
    }
    namespace MS01_Inspection {
        class Image {
            +string sha256
        }
        class Inspection {
            +uuid id
            +string source
            +string resultat
            +int revision
            +string verdict
        }
        class CarteChaleur {
            +string model_sha256
            +int registry_version
        }
        class Revue {
            +int revision
            +string relecteur
            +string verdict
        }
        class SessionVideo {
            +string origine
            +int frames_processed
            +int unique_tracks
            +string record_sha256
        }
        class EvenementVideo {
            +int seq
            +string type
            +int track_id
        }
    }
    namespace MS02_Vision {
        class DecisionRoutage {
            +string action
            +string raison
            +string resultat
            +bool conformity_claimed
        }
    }
    namespace MS03_Donnees {
        class JeuDeDonnees {
            +string id
            +string nom
            +string licence
        }
        class VersionJeu {
            +string version
            +string parent_version
            +json provenance
        }
        class Publication {
            +string couche
            +json qualite
        }
        class OperationPublication {
            +string etat
            +int tentatives
        }
    }
    namespace MS05_Qualite {
        class EnregistrementQualite {
            +string produit
            +string source
            +string verdict
            +string decision
        }
        class Alerte {
            +string type
            +string severite
            +string statut
            +int occurrences
        }
    }
    Produit "1" --> "*" VersionModele : produit
    VersionModele "1" --> "*" Approbation
    VersionModele "1" --> "*" Deploiement
    Inspection "*" --> "1" Image : sha256
    Inspection "1" --> "0..1" CarteChaleur
    Inspection "1" --> "*" Revue
    Inspection ..> VersionModele : version résolue
    SessionVideo "1" --> "*" EvenementVideo
    DecisionRoutage ..> Produit : modèle d'anomalie choisi
    JeuDeDonnees "1" --> "*" VersionJeu
    VersionJeu "1" --> "*" Publication : bronze, silver, gold
    VersionJeu "1" --> "0..1" OperationPublication
    Inspection ..> EnregistrementQualite : faits anonymes
    Revue ..> EnregistrementQualite : label humain définitif
    EnregistrementQualite ..> Alerte : dérive ou dégradation
    note for DecisionRoutage "Expérimental : aucune décision conforme n'existe, conformity_claimed vaut toujours faux"
    note for Alerte "Aucune action automatique : ni réentraînement, ni promotion, ni retour arrière"
```
<!-- /uml -->

## 9.6 Modèles de données

### 9.6.1 MS07 : comptes et sécurité (PostgreSQL)

<!-- uml:donnees/01-ms07-comptes-securite -->
```mermaid
erDiagram
    roles ||--o{ role_permissions : accorde
    permissions ||--o{ role_permissions : concerne
    roles ||--o{ accounts : porte
    accounts ||--o{ login_sessions : ouvre
    login_sessions ||--o{ refresh_credentials : contient
    accounts ||--o{ api_keys : possede
    accounts {
        uuid id PK
        string username UK
        string password_hash
        string kind
        string role FK
        string service_audience
        json service_scopes
        datetime disabled_at
    }
    login_sessions {
        uuid id PK
        uuid account_id FK
        string audience
        datetime expires_at
        datetime revoked_at
    }
    refresh_credentials {
        string fingerprint PK
        uuid session_id FK
        datetime consumed_at
    }
    api_keys {
        uuid id PK
        uuid account_id FK
        string prefix
        string fingerprint UK
        json scopes
        datetime expires_at
        datetime revoked_at
        uuid rotated_from
    }
    audit_events {
        bigint id PK
        datetime at
        string event
        uuid actor_id
        uuid target_id
        uuid session_id
    }
    login_buckets {
        string key PK
        datetime expires_at
        int failures
    }
```
<!-- /uml -->

### 9.6.2 MS01 : inspections et vidéo (SQLite)

<!-- uml:donnees/02-ms01-inspections-video -->
```mermaid
erDiagram
    images ||--o{ inspections : "sha256"
    inspections ||--o{ reviews : "revisions"
    inspections ||--o| heatmaps : "preuve visuelle"
    video_sessions ||--o{ video_events : "evenements"
    images {
        string sha256 PK
        string pixels_sha256
        blob png
    }
    inspections {
        string id PK
        string owner
        string request_key "unique avec owner"
        string product
        string source "operational ou qualification"
        string sha256 FK
        string result
        real margin
        int revision
        string verdict
    }
    reviews {
        string inspection_id PK
        int revision PK
        string reviewer
        string payload
    }
    heatmaps {
        string inspection_id PK
        string model_sha256
        int registry_version
        blob png
    }
    video_sessions {
        string owner PK
        string session_id PK
        string origin "simulation ou physical_unverified"
        int frames_processed
        int frames_dropped
        int unique_tracks
        string record_sha256
        string chain_head
        string detector_sha256
        string tracker
    }
    video_events {
        string owner PK
        string session_id PK
        int seq PK
        string type
        int track_id
        string origin
    }
```
<!-- /uml -->

### 9.6.3 MS03 : catalogue de données (PostgreSQL)

<!-- uml:donnees/03-ms03-catalogue -->
```mermaid
erDiagram
    categories ||--o{ datasets : classe
    datasets ||--o{ dataset_versions : versions
    dataset_versions ||--o{ dataset_versions : "parent_version"
    dataset_versions ||--o{ publications : "bronze silver gold"
    dataset_versions ||--o| operations : "transfert"
    publications ||--o{ object_references : contient
    objects ||--o{ object_references : "sha256"
    operations ||--o{ operation_events : journal
    datasets {
        string id PK
        string name
        string category FK
        text license
    }
    dataset_versions {
        string dataset_id PK
        string version PK "SHA-256 de 64 caractères"
        string parent_version
        json provenance
    }
    publications {
        string dataset_id PK
        string version PK
        string layer PK "bronze silver ou gold"
        json quality
        datetime ready_at
    }
    objects {
        string sha256 PK
        bigint size_bytes
    }
    object_references {
        string dataset_id PK
        string version PK
        string layer PK
        text relative_path PK
        string sha256 FK
        string kind
    }
    operations {
        uuid id PK
        string dataset_id
        string version
        string state "transferring failed ready"
        bigint attempts
    }
    operation_events {
        bigint id PK
        uuid operation_id FK
        string event
    }
```
<!-- /uml -->

### 9.6.4 MS04 : gouvernance des modèles (SQLite)

<!-- uml:donnees/04-ms04-gouvernance-modeles -->
```mermaid
erDiagram
    products ||--o{ versions : "produit"
    versions ||--o{ approvals : approuvee
    versions ||--o{ deployments : "model_id"
    versions ||--o{ history : journal
    products {
        string code PK
        string name
        string mode "experimental ou diagnostic"
        string origin "custom ou mvtec_ad"
    }
    versions {
        string id PK
        string name
        int version
        string product
        string algorithm
        string sha256
        string status "REGISTERED a RETIRED"
        int fixture
    }
    approvals {
        string model_id PK
        string environment PK
        string actor
        string reason
        string at
    }
    deployments {
        string product PK
        string environment PK
        int generation PK
        string model_id FK
        string previous_id FK
        string actor
        string kind
    }
    history {
        int id PK
        string model_id FK
        string action
        string actor
        string reason
    }
```
<!-- /uml -->

### 9.6.5 MS05 et MS06 (SQLite)

<!-- uml:donnees/05-ms05-qualite -->
```mermaid
erDiagram
    runs ||--o{ reports : produit
    records {
        string id PK
        string product
        string source
        string verdict
        string model
        string model_version
        int registry_version
        real raw_score
        real image_threshold
        string decision
    }
    baselines {
        string id PK
        string product
        string source
        string record_ids
    }
    runs {
        string id PK
        string trigger
        string status
        string prefect_flow_run_id
    }
    reports {
        string id PK
        string run_id FK
        string kind
        string product
        string status
    }
    alerts {
        string id PK
        string dedup_key
        string kind
        string severity
        string status "open acknowledged resolved"
        int occurrences
    }
    video_events_ms05 {
        string origin PK
        string session_id PK
        int seq PK
        string type
    }
```
<!-- /uml -->

<!-- uml:donnees/06-ms06-conversations -->
```mermaid
erDiagram
    conversations ||--o{ turns : contient
    conversations {
        string id PK
        string owner
        string title
        int revision
    }
    turns {
        string conversation_id PK
        int sequence PK
        string message
        string reply
    }
```
<!-- /uml -->

MS05 ne contient **ni image ni identité d'opérateur** : `records` ne stocke que des descripteurs agrégés (luminosité, contraste, couleur moyenne, dimensions) et des décisions. La table `video_events_ms05` représente la table `video_events` de MS05 (renommée ici pour la distinguer de celle de MS01).

## 9.7 Diagrammes d'activité

### 9.7.1 Inspection d'une image

Du dépôt de l'image à la revue humaine. La décision n'est jamais « conforme » : Screw est `human_review_required`, les autres classes sont `experimental_anomaly` ou `experimental_no_anomaly`.

<!-- uml:activite/01-inspection-image -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 30, "nodeSpacing": 25, "padding": 6}}}%%
flowchart TB
    subgraph E1["1. Accès et idempotence"]
        direction LR
        A(["Image PNG et produit choisi"]) --> B{"Droit d'analyse ?"}
        B -->|"oui"| C{"Clé de requête connue ?"}
        B -->|"non"| B1(["401 ou 403"])
        C -->|"oui"| C1(["Inspection existante renvoyée"])
    end
    subgraph E2["2. Résolution du modèle et inférence"]
        direction LR
        D["MS01 : jeton de service. MS02 : résolution du modèle auprès de MS04"] --> F{"SHA-256 conforme ?"}
        F -->|"oui"| G["MS02 : inférence CPU PatchCore, score brut et carte"]
        F -->|"non"| F1(["Refus, échec fermé"])
    end
    subgraph E3["3. Décision, jamais conforme"]
        direction LR
        H{"Screw ?"} -->|"oui"| H1["human_review_required"]
        H -->|"non"| I{"Score au-dessus du seuil gelé ?"}
        I -->|"oui"| I1["experimental_anomaly"]
        I -->|"non"| I2["experimental_no_anomaly"]
    end
    subgraph E4["4. Enregistrement et revue humaine"]
        direction LR
        J["MS01 : contrôle la version, enregistre, répond 201"] --> M{"Revue humaine ?"}
        M -->|"oui"| M1["Verdict définitif : label pour MS05"]
        M -->|"non"| N(["Fin"])
        M1 --> N
    end
    E1 -->|"clé inconnue"| E2
    E2 -->|"poids vérifiés"| E3
    E3 --> E4
    classDef stop fill:#fff4e0,stroke:#b26a00,color:#3d2500,stroke-dasharray:5 3
    class B1,C1,F1 stop
```
<!-- /uml -->

### 9.7.2 Routage multi-objets et abstention

Politique `l15c3-1` de MS02 : une suite de garde-fous aboutit à une abstention motivée ou à un signal expérimental, jamais à une déclaration de conformité.

<!-- uml:activite/02-routage-multi-objets -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 30, "nodeSpacing": 25, "padding": 6}}}%%
flowchart TB
    subgraph P1["1. Détection et filtres sur l'objet"]
        direction LR
        A(["Image, produit déclaré facultatif"]) --> B["Détecteur YOLO26n, par confiance décroissante"]
        B --> G1{"Huit objets au plus ?"}
        G1 -->|"oui"| G2{"Classe connue ?"}
        G2 -->|"oui"| G3{"Confiance et taille ?"}
        G1 -->|"non"| X1["abstention : too_many_objects"]
        G2 -->|"non"| X2["abstention : unknown_detector_class"]
        G3 -->|"non"| X3["abstention : low_detection_confidence ou crop_too_small"]
    end
    subgraph P2["2. Identité de la pièce et modèle disponible"]
        direction LR
        G4{"Nut ou Screw ?"} -->|"oui"| G5{"Produit déclaré ?"}
        G5 -->|"oui"| G6{"Modèle qualifié ?"}
        G6 -->|"oui"| G7{"Cadrage ?"}
        G4 -->|"non"| X4["abstention : no_anomaly_model, Bolt et Washer"]
        G5 -->|"non"| X5["abstention : part_identity_unconfirmed ou declared_product_mismatch"]
        G6 -->|"non"| X6["abstention : model_unavailable ou model_not_qualified"]
        G7 -->|"non"| X7["abstention : framing_mismatch, plusieurs objets ou objet trop petit"]
    end
    subgraph P3["3. Analyse et rapport"]
        direction LR
        K["Analyse de l'image entière par le modèle du produit"] --> L{"Analyse réussie ?"}
        L -->|"oui"| M["human_review_required, anomaly_suspected ou no_anomaly_signal_experimental"]
        L -->|"non"| X8["abstention : analysis_failed"]
        M --> S["Rapport : objets analysés et abstentions, policy l15c3-1, conformity_claimed faux"]
        X8 --> S
        S --> Z(["Aucune pièce n'est déclarée conforme"])
    end
    P1 -->|"objet éligible"| P2
    P2 -->|"cadrage admis"| P3
    classDef abst fill:#fff4e0,stroke:#b26a00,color:#3d2500,stroke-dasharray:5 3
    class X1,X2,X3,X4,X5,X6,X7,X8 abst
```
<!-- /uml -->

## 9.8 Authentification et permissions

### 9.8.1 Chemins d'authentification

MS07 est la seule autorité d'émission. Les comptes humains reçoivent un JWT par connexion ; les identités techniques par jeton de service ou par échange d'une clé d'API. MS01 à MS06 ne valident que des JWT.

<!-- uml:securite/01-chemins-authentification -->
```mermaid
%%{init: {"flowchart": {"rankSpacing": 55, "nodeSpacing": 30, "padding": 10, "subGraphTitleMargin": {"top": 6, "bottom": 34}}}}%%
flowchart TB
    subgraph ID["Identités"]
        H["Personne, six rôles"]
        T["Identité technique provisionnée : compte de type service"]
        P["Prometheus"]
    end
    subgraph M7["MS07 Authentication"]
        LG["/auth/login et /auth/refresh"]
        ST["/auth/service-tokens"]
        AK["/auth/api-key-tokens : 60 échanges par minute"]
        AD["/api-keys : création, rotation, révocation par l'administrateur"]
        IN["Autorité de session : introspection"]
    end
    subgraph TK["Jetons"]
        JU["JWT utilisateur RS256, 300 s au plus, audience"]
        JS["JWT de service : audience unique, portées bornées"]
        SC["Jeton de scrape"]
    end
    subgraph SV["Services MS01 à MS06"]
        API["API REST : signature, émetteur, audience, expiration, permission"]
        WS["WebSocket MS02 : JWT utilisateur, revalidation périodique"]
        MET["/metrics : jeton de scrape obligatoire"]
        HL["/health/live et /health/ready : sans authentification"]
    end
    NOTE["Aucun microservice métier n'accepte une clé d'API : seule MS07 l'échange contre un JWT court"]
    H -->|"identifiant et mot de passe"| LG --> JU
    T -->|"identifiant et secret"| ST --> JS
    T -->|"clé d'API"| AK --> JS
    AD -.->|"secret montré une fois, empreinte seule stockée"| AK
    JU --> API & WS
    JS --> API
    P --> SC --> MET
    API -->|"écritures sensibles : session active ?"| IN
    NOTE -.-> AK
    classDef hist fill:#eceff1,stroke:#546e7a,color:#1f2a30
    class NOTE hist
```
<!-- /uml -->

### 9.8.2 Permissions de l'assistant MS06

<!-- uml:securite/02-permissions-assistant -->
```mermaid
flowchart TB
    U["Utilisateur : jetons d'audience émis par MS07, un par service utilisé"]
    subgraph M6["MS06 Assistant : permissions propres, jeton d'audience diagnostics"]
        D1["diagnostics:read : lister et relire ses conversations. Rôles : admin, quality_manager, operator"]
        D2["diagnostics:create : créer, poser une question, supprimer. Rôles : admin, quality_manager"]
        DL["Jetons délégués : un en-tête par service, même utilisateur, type utilisateur obligatoire"]
        PL["Outils exposés seulement si la permission aval est détenue, trois appels au plus par tour"]
    end
    subgraph OUT["Outils en lecture seule et services appelés"]
        G1["inspections, inspection : inspections:read"] --> S1["MS01"]
        G2["vision_models : inspections:read. Analyse d'image éphémère : inspections:create"] --> S2["MS02"]
        G3["datasets : datasets:read"] --> S3["MS03"]
        G4["models, products : models:read"] --> S4["MS04"]
        G5["kpis, alerts, forecast : quality:read"] --> S5["MS05"]
    end
    NO["Aucun outil de revue, de publication, de déploiement ni d'écriture de données"]
    U -->|"JWT audience diagnostics"| D1 & D2
    U -->|"en-têtes x-service-authorization"| DL
    D1 --> PL
    D2 --> PL
    DL --> PL
    PL --> G1 & G2 & G3 & G4 & G5
    S1 & S2 & S3 & S4 & S5 --> RV["Chaque service aval revérifie signature, audience et permission du jeton délégué"]
    classDef hist fill:#eceff1,stroke:#546e7a,color:#1f2a30
    class NO,RV hist
```
<!-- /uml -->

### 9.8.3 Couverture des routes

Le rapport généré [couverture-authentification.md](../uml/couverture-authentification.md) classe les routes HTTP des sept services par garde, permission et type de porteur ; `python tools/docs/auth_coverage.py check` échoue si une route n'a pas de garde reconnue.

## 9.9 Limites de la modélisation

- **Notation :** Mermaid ne couvre pas tout UML (pas de cas d'utilisation ni de déploiement natifs). Les diagrammes sont cohérents avec les chapitres 1 à 8 mais ne sont pas générés automatiquement depuis le code : en cas de changement de schéma, ils doivent être mis à jour à la main.
- **Périmètre :** seules les tables et transitions portant une règle métier sont détaillées. Les tables techniques (`alembic_version`, index, `sync_state`, `video_cursors`) sont omises.
- **Séquences :** elles suivent les routes et règles documentées. Les échanges internes de MS07 et du publisher sont résumés ; le détail des en-têtes et des codes d'erreur est dans les contrats OpenAPI des services.
- **Statuts :** tout ce qui est décrit est soit opérationnel en qualification locale, soit expérimental ; rien n'est une validation physique ni une promotion en production. Screw reste `human_review_required` et la qualité prédictive reste un NO-GO exploratoire.
- **Validation :** les 28 diagrammes sont rendus en SVG et PNG avec Mermaid 11.17.2 dans un Chrome sans interface, puis relus sur image (chevauchements, textes, flèches) ; `uml_tool.py check` vérifie que sources, chapitre et exports restent cohérents. Les plus larges (déploiement Docker, composants, classes métier) sont conçus pour une page en paysage ou un diaporama ; la lisibilité mesurée est indiquée dans l'[index](../uml/README.md#lisibilité-des-exports).
- **Historique de sécurité :** les exceptions de vulnérabilité proposées en L17.A.1ter ont été appliquées ensuite (voir `docs/refactoring/l17a2pre-residual-risks.md`) ; elles expirent le 2027-03-31.
