# Diagrammes UML de VisionQuality AI 360

Index des sources Mermaid, de leurs exports et de leur statut. Le chapitre rédigé est [`docs/technical/09-uml-et-modelisation.md`](../technical/09-uml-et-modelisation.md) ; il embarque les mêmes blocs (aucun diagramme n'est maintenu à deux endroits : la source est ici).

Principes : les diagrammes décrivent ce qui est implémenté, relevé dans le code et les migrations. Ils ne sont **pas générés depuis le code** : un changement de schéma ou de route demande une mise à jour manuelle. Seule la couverture d'authentification des routes est générée ([couverture-authentification.md](couverture-authentification.md)).

## Légende des statuts

| Statut | Signification | Repère dans les diagrammes |
|---|---|---|
| Opérationnel | fonctionne dans la pile Docker actuelle, qualifié en local | vert, plein |
| Expérimental | résultat à revue humaine, jamais une déclaration de conformité | orange, tirets |
| NO-GO scientifique | non qualifié : Screw reste `human_review_required`, la qualité prédictive reste exploratoire | rouge, pointillé |
| Historique | qualification passée, ne décrit pas le déploiement actuel (Kubernetes) | gris |

Le statut est aussi écrit dans le texte des nœuds (« expérimental », « NO-GO »), la couleur n'est jamais le seul porteur. Le déploiement actuel est la pile Docker (`deploiement/01`) ; Kubernetes (`deploiement/02`) est une qualification historique sur des clusters kind jetables (images net11 et net12, profil complet partiellement qualifié).

## Diagrammes

| Source | Contenu | Code de référence | Statut | Fichiers |
|---|---|---|---|---|
| `cas-utilisation/01-roles-et-permissions` | Six rôles et leurs cas d'utilisation | `services/ms07-authentication/src/ms07_authentication/migrations` (0001 à 0004) | opérationnel | [`.mmd`](cas-utilisation/01-roles-et-permissions.mmd), [SVG](exports/svg/cas-utilisation/01-roles-et-permissions.svg), [PNG](exports/png/cas-utilisation/01-roles-et-permissions.png) |
| `architecture/01-composants` | Composants, interfaces et dépendances | `deploy/compose`, `packages/vq360-jwt-contract` | opérationnel | [`.mmd`](architecture/01-composants.mmd), [SVG](exports/svg/architecture/01-composants.svg), [PNG](exports/png/architecture/01-composants.png) |
| `architecture/02-vue-globale` | Vue d'ensemble par couches, avec statut des composants | chapitres 1 à 8 de `docs/technical` | opérationnel, expérimental et NO-GO distingués | [`.mmd`](architecture/02-vue-globale.mmd), [SVG](exports/svg/architecture/02-vue-globale.svg), [PNG](exports/png/architecture/02-vue-globale.png) |
| `architecture/03-data-engineering-mlops` | Donnée brute, entraînement, registre, décision humaine | `services/ms03-data-engineering`, `services/ms04-ml-lifecycle` | modèles expérimentaux, aucune promotion automatique | [`.mmd`](architecture/03-data-engineering-mlops.mmd), [SVG](exports/svg/architecture/03-data-engineering-mlops.svg), [PNG](exports/png/architecture/03-data-engineering-mlops.png) |
| `deploiement/01-docker-pile-principale` | Pile Docker actuelle : 24 conteneurs, net7 à net18 | `deploy/compose`, `deploy/vq360.py` | opérationnel | [`.mmd`](deploiement/01-docker-pile-principale.mmd), [SVG](exports/svg/deploiement/01-docker-pile-principale.svg), [PNG](exports/png/deploiement/01-docker-pile-principale.png) |
| `deploiement/02-kubernetes-qualification` | Kubernetes et Terraform, cluster kind jetable | `deploy/k8s`, `deploy/terraform` | historique, qualifié partiellement (net11 et net12) | [`.mmd`](deploiement/02-kubernetes-qualification.mmd), [SVG](exports/svg/deploiement/02-kubernetes-qualification.svg), [PNG](exports/png/deploiement/02-kubernetes-qualification.png) |
| `sequences/01-connexion-jwt` | Connexion et accès autorisé | `services/ms07-authentication/.../api/routes.py` | opérationnel | [`.mmd`](sequences/01-connexion-jwt.mmd), [SVG](exports/svg/sequences/01-connexion-jwt.svg), [PNG](exports/png/sequences/01-connexion-jwt.png) |
| `sequences/02-inspection-image` | Inspection d'une image | `services/ms01-inspection/src/ms01_inspection/api.py` | opérationnel, résultat expérimental | [`.mmd`](sequences/02-inspection-image.mmd), [SVG](exports/svg/sequences/02-inspection-image.svg), [PNG](exports/png/sequences/02-inspection-image.png) |
| `sequences/03-flux-video-suivi-revocation` | Flux vidéo, suivi et révocation | `services/ms02-computer-vision/src/ms02_vision/api.py` | opérationnel, simulation et physique séparés | [`.mmd`](sequences/03-flux-video-suivi-revocation.mmd), [SVG](exports/svg/sequences/03-flux-video-suivi-revocation.svg), [PNG](exports/png/sequences/03-flux-video-suivi-revocation.png) |
| `sequences/04-modele-approbation-retour-arriere` | Approbation, sélection, retour arrière d'un modèle | `services/ms04-ml-lifecycle/src/ms04_registry/api.py` | opérationnel | [`.mmd`](sequences/04-modele-approbation-retour-arriere.mmd), [SVG](exports/svg/sequences/04-modele-approbation-retour-arriere.svg), [PNG](exports/png/sequences/04-modele-approbation-retour-arriere.png) |
| `sequences/05-revue-labels-evaluation` | Revue humaine, label validé, évaluation | `services/ms01-inspection`, `services/ms05-quality-intelligence` | expérimental | [`.mmd`](sequences/05-revue-labels-evaluation.mmd), [SVG](exports/svg/sequences/05-revue-labels-evaluation.svg), [PNG](exports/png/sequences/05-revue-labels-evaluation.png) |
| `sequences/06-publication-jeu-de-donnees` | Publication d'un jeu de données | `services/ms03-data-engineering/.../api/publication.py` | opérationnel | [`.mmd`](sequences/06-publication-jeu-de-donnees.mmd), [SVG](exports/svg/sequences/06-publication-jeu-de-donnees.svg), [PNG](exports/png/sequences/06-publication-jeu-de-donnees.png) |
| `sequences/07-assistant-tool-calling` | Consultation par l'assistant | `services/ms06-assistant/src/ms06_assistant` | opérationnel, lecture seule | [`.mmd`](sequences/07-assistant-tool-calling.mmd), [SVG](exports/svg/sequences/07-assistant-tool-calling.svg), [PNG](exports/png/sequences/07-assistant-tool-calling.png) |
| `classes/01-authentification` | Classes d'authentification | `services/ms07-authentication/.../domain` | opérationnel | [`.mmd`](classes/01-authentification.mmd), [SVG](exports/svg/classes/01-authentification.svg), [PNG](exports/png/classes/01-authentification.png) |
| `classes/02-domaine-metier` | Entités métier de MS01 à MS05 | `services/ms0[1-5]-*/src` | opérationnel | [`.mmd`](classes/02-domaine-metier.mmd), [SVG](exports/svg/classes/02-domaine-metier.svg), [PNG](exports/png/classes/02-domaine-metier.png) |
| `etats/01-version-de-modele` | Cycle de vie d'une version de modèle | `services/ms04-ml-lifecycle/src/ms04_registry/store.py` | opérationnel | [`.mmd`](etats/01-version-de-modele.mmd), [SVG](exports/svg/etats/01-version-de-modele.svg), [PNG](exports/png/etats/01-version-de-modele.png) |
| `etats/02-operation-de-publication` | États d'une opération de publication | `services/ms03-data-engineering/.../persist_publication.py` | opérationnel | [`.mmd`](etats/02-operation-de-publication.mmd), [SVG](exports/svg/etats/02-operation-de-publication.svg), [PNG](exports/png/etats/02-operation-de-publication.png) |
| `etats/03-alerte` | États d'une alerte | `services/ms05-quality-intelligence/src/ms05_quality` | opérationnel | [`.mmd`](etats/03-alerte.mmd), [SVG](exports/svg/etats/03-alerte.svg), [PNG](exports/png/etats/03-alerte.png) |
| `activite/01-inspection-image` | Activité d'inspection d'une image | `services/ms01-inspection`, `services/ms02-computer-vision` | opérationnel, résultat expérimental | [`.mmd`](activite/01-inspection-image.mmd), [SVG](exports/svg/activite/01-inspection-image.svg), [PNG](exports/png/activite/01-inspection-image.png) |
| `activite/02-routage-multi-objets` | Routage multi-objets et abstention (politique l15c3-1) | `services/ms02-computer-vision/src/ms02_vision/routing.py` | expérimental, Screw NO-GO | [`.mmd`](activite/02-routage-multi-objets.mmd), [SVG](exports/svg/activite/02-routage-multi-objets.svg), [PNG](exports/png/activite/02-routage-multi-objets.png) |
| `securite/01-chemins-authentification` | Comptes, jetons de service et clés d'API | `services/ms07-authentication` | opérationnel | [`.mmd`](securite/01-chemins-authentification.mmd), [SVG](exports/svg/securite/01-chemins-authentification.svg), [PNG](exports/png/securite/01-chemins-authentification.png) |
| `securite/02-permissions-assistant` | Permissions propres de MS06 et jetons délégués | `services/ms06-assistant` | opérationnel | [`.mmd`](securite/02-permissions-assistant.mmd), [SVG](exports/svg/securite/02-permissions-assistant.svg), [PNG](exports/png/securite/02-permissions-assistant.png) |
| `donnees/01-ms07-comptes-securite` | Modèle de données MS07 (PostgreSQL) | migrations MS07 | opérationnel | [`.mmd`](donnees/01-ms07-comptes-securite.mmd), [SVG](exports/svg/donnees/01-ms07-comptes-securite.svg), [PNG](exports/png/donnees/01-ms07-comptes-securite.png) |
| `donnees/02-ms01-inspections-video` | Modèle de données MS01 (SQLite) | `services/ms01-inspection` | opérationnel | [`.mmd`](donnees/02-ms01-inspections-video.mmd), [SVG](exports/svg/donnees/02-ms01-inspections-video.svg), [PNG](exports/png/donnees/02-ms01-inspections-video.png) |
| `donnees/03-ms03-catalogue` | Modèle de données MS03 (PostgreSQL) | `services/ms03-data-engineering` | opérationnel | [`.mmd`](donnees/03-ms03-catalogue.mmd), [SVG](exports/svg/donnees/03-ms03-catalogue.svg), [PNG](exports/png/donnees/03-ms03-catalogue.png) |
| `donnees/04-ms04-gouvernance-modeles` | Modèle de données MS04 (SQLite) | `services/ms04-ml-lifecycle` | opérationnel | [`.mmd`](donnees/04-ms04-gouvernance-modeles.mmd), [SVG](exports/svg/donnees/04-ms04-gouvernance-modeles.svg), [PNG](exports/png/donnees/04-ms04-gouvernance-modeles.png) |
| `donnees/05-ms05-qualite` | Modèle de données MS05 (SQLite) | `services/ms05-quality-intelligence` | qualité prédictive NO-GO exploratoire | [`.mmd`](donnees/05-ms05-qualite.mmd), [SVG](exports/svg/donnees/05-ms05-qualite.svg), [PNG](exports/png/donnees/05-ms05-qualite.png) |
| `donnees/06-ms06-conversations` | Modèle de données MS06 (SQLite) | `services/ms06-assistant` | opérationnel | [`.mmd`](donnees/06-ms06-conversations.mmd), [SVG](exports/svg/donnees/06-ms06-conversations.svg), [PNG](exports/png/donnees/06-ms06-conversations.png) |

Les 28 sources sont exportées en SVG et en PNG (échelle 2) dans [`exports/`](exports/manifest.json). Pour le rapport et le diaporama, préférer le SVG (texte vectoriel, sans `foreignObject`, compatible PowerPoint) ou le PNG à 2x.

## Lisibilité des exports

Taille de police effective mesurée en pixels, diaporama 16:9 (1200 x 560) et page A4 (meilleure orientation) ; 6 est la limite de lecture sur papier, moins est à projeter en plein écran.

| Diagramme | Taille (px) | Diaporama | A4 |
|---|---|---|---|
| `classes/02-domaine-metier` | 2686 x 1537 | 5,8 | 5,4 |
| `architecture/01-composants` | 2516 x 1203 | 7,4 | 5,7 |
| `deploiement/01-docker-pile-principale` | 2644 x 1100 | 7,3 | 5,4 |
| `securite/01-chemins-authentification` | 2650 x 819 | 7,2 | 5,4 |
| `sequences/03-flux-video-suivi-revocation` | 2237 x 1236 | 7,2 | 6,4 |
| les 23 autres | de 278 x 475 à 2207 x 1197 | 6,4 à 39,1 | 6,2 à 30,3 |

Défaut cosmétique connu : dans `classes/02-domaine-metier`, les cadres MS04 et MS01 se touchent sur quelques pixels (Mermaid ignore l'espacement demandé pour les espaces de noms) ; aucun texte n'est masqué. Dans `securite/02-permissions-assistant`, deux étiquettes d'arête frôlent le titre du cadre MS06.

Les quatre premiers sont à placer en page paysage ou seuls sur une diapositive, en agrandissant le SVG ; aucun n'a été simplifié au détriment du contenu.

## Régénérer

Prérequis : Google Chrome et le paquet npm `mermaid` 11.17.2 installé hors du dépôt (par exemple `npm install mermaid@11.17.2` dans un dossier temporaire). Rien n'est téléchargé par l'outil et aucun conteneur n'est nécessaire.

```powershell
python tools/docs/uml_tool.py render --mermaid-js <dossier>/node_modules/mermaid/dist/mermaid.min.js
python tools/docs/uml_tool.py sync      # recopie les sources dans le chapitre 9
python tools/docs/uml_tool.py check     # sources, chapitre, index, exports à jour
python tools/docs/auth_coverage.py write
python tools/docs/auth_coverage.py check
```

`VQ360_CHROME` désigne un autre exécutable Chrome. `render --only <catégorie>/<nom>` ne régénère qu'un diagramme.

## Note historique sur les exceptions de sécurité

Les exceptions orjson CVE-2026-120506 et libxml2 CVE-2026-6653 **proposées** en L17.A.1ter (`docs/refactoring/l17a1ter-security-qualification.md`) ont été **appliquées** ensuite (`docs/refactoring/l17a2pre-residual-risks.md`). Avec libsqlite3-0 CVE-2025-7458 et zlib1g CVE-2023-45853, elles expirent toutes le 2027-03-31 (`tools/security/trivy_exceptions.json`). La vulnérabilité de gosu CVE-2025-68121 n'a volontairement pas d'exception. Ces exceptions n'ont rien à voir avec la conformité des pièces : aucune pièce détectée n'est déclarée conforme.
