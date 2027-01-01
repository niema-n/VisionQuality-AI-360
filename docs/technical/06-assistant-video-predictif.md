# 6. Assistant multimodal, vidéo, détecteur et qualité prédictive

## 6.1 Assistant MS06 — expérimental

- **Modèle :** Qwen3-VL 2B Instruct (`qwen3-vl:2b-instruct`, Apache-2.0), exécuté par Ollama sur l'hôte avec digest épinglé ; `python deploy/vq360.py ollama` le récupère. Sélection : `services/ms06-assistant/docs/l13-selection.md`.
- **Tool Calling :** l'assistant consulte MS01 (inspections) et MS04 (modèles et déploiements) en lecture seule. Chaque constat métier garde son endpoint, la date de consultation et le SHA-256 du JSON transmis ; les observations du modèle sont des **hypothèses** et les recommandations demandent une validation humaine.
- **Refus et erreurs :** citations, refus et erreurs d'outil qualifiés (`net5-consolidation.md`) ; pour Screw, la qualification prédictive reste NO-GO et la revue humaine est obligatoire. Conversations privées par utilisateur (SQLite), isolation testée ; lectures PDF concurrentes testées (`docs/refactoring/l16fd-report.md`).
- **Qualification :** consultations MS01 et MS04 réelles avec Tool Calling (`net5-consolidation.md`, `l16fe-final-acceptance.md`).

## 6.2 Détecteur de pièces (MS02)

Voir le chapitre 4.4. Endpoint `POST /v1/detections`, limites d'entrée (PNG seulement, taille maximale avec réponse 413, confiance bornée), 2 analyses simultanées. Le portail affiche « EXPÉRIMENTAL » et « SIMULATION » ; une pièce **détectée n'est jamais une pièce conforme**.

## 6.3 Flux vidéo et suivi multi-objets (L15C.4 à 4C)

- **Flux :** WebSocket `/v1/live` et `/v1/live/tracking` de MS02, mêmes garde-fous (origine autorisée, `inspections:create`, jeton invalide 4401, poignée de main mal formée 1003).
- **ByteTrack :** implémentation **originale** du schéma publié (Zhang et al., ECCV 2022 ; dépôt de référence MIT) : association IoU et appariement hongrois, boîtes à score élevé puis faible. Paramètres versionnés : confirmation après 3 correspondances, tampon d'occultation de 30 images, score de nouvelle piste 0,6, seuil bas 0,1. Le tracker d'Ultralytics (AGPL-3.0) n'est pas utilisé. 11 tests unitaires déterministes.
- **Identifiants et comptage :** un identifiant n'est jamais réutilisé dans une session ni partagé entre sessions ; événements `enter`, `exit` et `line_crossing` (une fois par piste). On compte des **pistes uniques, pas des pièces physiques**.
- **Traçabilité :** SHA-256 de chaque image et chaîne de hachage (session, rang, image, pistes) recalculable côté client.
- **Surcharge :** jamais de file d'attente ; seules les images les plus récentes sont analysées, les périmées sont abandonnées et comptées. Limites : 3 flux et 2 analyses simultanées (externalisées, conservées). Cadence du portail : contre-pression et AIMD ; plafond mesuré d'environ 7 images/s (cible 8).
- **Révocation des sessions :** le flux présente un jeton neuf minté par MS07 (renouvellement toutes les 2 s) ; une révocation de session coupe le flux en **4,1 à 4,2 s** (DEP.3A.2), sans introspection à chaque image ; jeton recyclé refusé.
- **Persistance (MS01) :** sessions, pistes confirmées, franchissements, abstentions et événements, idempotents (un seul 201 sur 8 persistances simultanées), avec provenance et contrôle d'accès ; les événements alimentent MS05 en séparant simulation et inspections physiques.
- **Analyse d'anomalies par piste :** optionnelle (`analyze: true`), asynchrone, seulement si l'identité du produit est confirmée, si la politique de routage l'autorise et si le modèle est `experimental_candidate` ; sinon `abstained`.
- **Statut :** simulation uniquement (images du jeu d'entraînement et de validation rejouées comme un flux). **Aucune validation physique**, aucune caméra, aucun convoyeur.

## 6.4 Qualité prédictive (L15ter) — expérimental, NO-GO

- **Cible :** prévoir une dégradation de qualité à un horizon de 24 h à partir d'agrégats d'inspection. **Données 100 % synthétiques** (simulateur temporel reproductible avec scénarios de dérive et de dégradation), strictement séparées des données réelles ; `promotable=false`.
- **Protocole préenregistré (SHA-256 `10ae75bf…`) :** découpage chronologique avec embargo, contrôles de fuite, baselines B0 à B3, Random Forest, XGBoost, LightGBM ; sélection, calibration isotonique et seuil sur la validation seule ; verrou avant ouverture du test ; évaluation unique.
- **Résultats sur le test (2 136 lignes, 351 positifs) :**

| Modèle | PR-AUC | Rappel | Précision | F1 | MCC | Brier |
|---|---|---|---|---|---|---|
| B2 (taux de drapeaux, référence métier) | 0,517 | 0,48 | 0,64 | 0,55 | 0,48 | 0,115 |
| B3 logistique | 0,440 | 0,48 | 0,59 | 0,53 | 0,45 | 0,108 |
| Random Forest | 0,484 | 0,38 | 0,57 | 0,46 | 0,39 | 0,111 |
| XGBoost | 0,391 | 0,39 | 0,48 | 0,43 | 0,34 | 0,125 |
| **LightGBM (candidat)** | **0,425** | 0,24 | 0,54 | 0,33 | 0,28 | 0,125 |

  Candidat − meilleure baseline : −0,015 (IC95 par blocs [−0,102 ; +0,075]) ; `exploratory_go = false`. La règle simple B2 bat les modèles ; les intervalles se recouvrent. Fausses alertes : 72 sur 156 alertes (46 %).
- **Dans le produit (MS05) :** module expérimental avec **B2 comme référence métier non qualifiée** (`GET /v1/predictive/experiment` et `/reference`), panneau « Qualité prédictive » du portail avec séparation stricte simulation/production et abstention sur les données réelles non éligibles. Aucune alerte industrielle automatique.
- Détail : `docs/l15ter-ml-preparation.md`, `docs/l15ter-cd-training.md`, `docs/l15ter-ef-predictive-module.md`, `docs/l15ter-g-deployment.md`.
