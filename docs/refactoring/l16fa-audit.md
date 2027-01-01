# L16.F.A - Audit frontend avant finition

Date : 2026-12-31. Audit seul : aucun code modifié, aucune donnée opérationnelle modifiée, aucun service ajouté. Pile principale (net13/net12/net11/net14) interrogée en lecture dans Chrome réel (canal `chrome`, **TLS strict, sans option d'ignorance de certificat**, CA local déjà approuvé). Mots de passe lus depuis les fichiers d'état, jamais affichés ; les captures montrent seulement le nom `vq-admin`.

Captures : `evidence/l16fa/screens/` (dossier non versionné) : `00-login`, `admin-<module>` (11 pages, bureau 1440 px), `mobile-*` (390 px) et `tablet-*` (820 px).

## T1 - Inventaire

11 routes (hash), 4 groupes, 1 page de connexion. Permission requise : Vue d'ensemble et Administration (aucune), Catalogue et ML Studio (`models:read`), Inspection image et en direct (`inspections:create`), Historique (`inspections:read`), Quality Intelligence et Qualité prédictive (`quality:read`), Data Studio (`datasets:read`), Assistant IA (`diagnostics:read`). Sources : `services/visionquality-frontend/src` (2 354 lignes, 19 fichiers).

## T5 - Visibilité par rôle (mesurée sur la navigation réelle)

| Rôle | Pages visibles |
|---|---|
| admin | 11 sur 11 |
| operator | 6 : Vue d'ensemble, Inspection image, Inspection en direct, Historique, Assistant IA, Administration |
| quality_manager | 8 : Vue d'ensemble, Catalogue, Historique, Quality Intelligence, Qualité prédictive, ML Studio, Assistant IA, Administration |
| ml_engineer | 7 : Vue d'ensemble, Catalogue, Quality Intelligence, Qualité prédictive, Data Studio, ML Studio, Administration |
| data_engineer | 3 : Vue d'ensemble, Data Studio, Administration |
| viewer | 3 : Vue d'ensemble, Historique, Administration |

Cohérent avec les permissions déclarées ; aucune page de trop constatée. Remarque P2 : tous les rôles voient « Administration » (mot de passe et sessions personnelles), ce qui est voulu mais le libellé suggère un accès plus large.

## T7a - Rejet du troisième flux vidéo (cause établie par le code)

- `ms02_vision/api.py:127` : `active = BoundedSemaphore(config.concurrent_analyses)`, défaut **2** (`settings.py`, bornes 1 à 4), non surchargé dans la pile. Ce plafond d'analyses simultanées est **partagé par tous les flux**.
- `live.py:46` et `live_tracking.py:418` : quand les deux emplacements sont pris, l'image est ignorée et le client reçoit `analysis_capacity_reached` (le flux n'est pas fermé). Avec trois flux, le troisième voit une part de ses images refusées : c'est ce rejet.
- Plafond d'ouverture des flux : `api.py:220`, `BoundedSemaphore(3)` écrit en dur (non configurable), partagé par `/v1/live` et le suivi. Le quatrième flux est refusé à l'ouverture.
- `ms02` utilise `cpu_threads` et `OMP_NUM_THREADS` à 4 : deux analyses simultanées saturent déjà la machine. Le plafond de 2 est donc une protection CPU voulue, pas un bogue.
- Correction proposée (à décider) : exposer les deux plafonds par variables d'environnement, afficher dans le portail « capacité atteinte » plutôt qu'une perte silencieuse, et documenter qu'au-delà de 2 flux l'échantillonnage adaptatif réduit la cadence par flux. Mesure préalable nécessaire avant de relever le plafond (ne pas l'augmenter à l'aveugle).

## T7b - Test PDF MS06 intermittent (hypothèse mesurée, non prouvée)

- `attachments.py:68` lance `pdf_text.py` dans un sous-processus : délai 5 s, limite CPU 3 s, mémoire 128 Mio, `stderr` jeté. Toute défaillance devient un 422 générique, sans trace.
- L'image n'a **aucun fichier `.pyc`** pour pypdf (0 trouvé) et `PYTHONDONTWRITEBYTECODE=1` : chaque extraction recompile pypdf. Mesure : import à froid 1,4 à 1,6 s sur machine au repos (pypdf 6 et 7 pareils), soit environ la moitié du budget CPU de 3 s et le tiers du délai de 5 s.
- L'unique échec observé s'est produit juste après un `uv pip install` et pendant une forte charge du moteur Docker ; il ne s'est pas reproduit en 4 passages. Cause la plus probable : marge insuffisante sous charge. Non démontrée.
- Corrections proposées : compiler le bytecode au build (`UV_COMPILE_BYTECODE=1`), journaliser le code de sortie et `stderr` tronqué, distinguer « délai dépassé » de « PDF invalide » dans le code d'erreur.

## Matrice des défauts

Aucun défaut P0 (pas de page inutilisable, pas de fuite de donnée, pas d'accès indu).

| # | Prio | Module | Constat | Capture | Correction proposée |
|---|---|---|---|---|---|
| 1 | P1 | Inspection en direct | Tableau « Historique vidéo » : l'identifiant de session s'affiche un caractère par ligne et le tableau déborde à droite (colonne « Fin » coupée) ; débordement horizontal de 247 px sur mobile et 198 px sur tablette | `admin-live`, `mobile-live`, `tablet-live` | identifiant tronqué (8 premiers caractères) avec copie, défilement horizontal contenu, pagination |
| 2 | P1 | Inspection en direct | L'historique accumule toutes les sessions de qualification (25 lignes), sans pagination ni filtre de provenance | `admin-live` | pagination et filtre simulation / physique non vérifiée |
| 3 | P1 | Data Studio | Les trois jeux MVTec s'affichent tous « mvtec_ad » : impossible de les distinguer (bottle, metal_nut, screw) | `admin-data` | afficher « mvtec_ad · bottle » (la catégorie existe dans le rapport) |
| 4 | P1 | Data Studio | Rapport MS03 affiché en clés anglaises brutes (« Schema Version », « N Files Total », « Files By Kind », « Image Pixel Dtypes ») ; tableau très long | `admin-data` | libellés français, sections repliables, résumé en tête |
| 5 | P1 | Quality Intelligence | Valeurs techniques brutes : « Observed Days », « Metric », « Experimental », « Status », `insufficient_data`, `reviewed_defect_rate` | `admin-quality` | libellés et valeurs traduits (« Données insuffisantes ») |
| 6 | P1 | Catalogue | Le catalogue mélange produits industriels et produits de qualification (« Produit QA L15 », « QA L15 synthetic product » x 6) ; aucune carte Bolt, Nut, Washer alors que le détecteur les traite ; Ceramic Cap et Toothbrush sans lien avec le périmètre | `admin-catalogue` | séparer ou masquer les produits de qualification par défaut |
| 7 | P1 | Data Studio / frontend-backend | Le portail interroge `…/catalogue/mvtec_ad-bottle/versions`, qui répond **404** ; le portail l'interprète comme « aucune version » : l'erreur reste visible dans la console et masque la différence entre « vide » et « inexistant » | `admin-data` | traiter 404 comme vide explicitement, ou ne pas interroger un jeu non publié |
| 8 | P2 | Data Studio | Formulaire d'import : « Choisir un fichier / Aucun fichier choisi » déborde sous le bouton ; champ « Version Gold qualifiée » sans exemple ni aide ; débordement de 85 px sur mobile | `admin-data`, `mobile-data` | grille responsive, texte d'aide |
| 9 | P2 | Qualité prédictive | Formats numériques mélangés (0.164 et 36,4 %) ; tableau de calibration avec « Classe 0 à 9 » sans légende ; panneau Evidently vide (« Aucun cycle Prefect ») sans explication | `admin-predictive` | séparateur décimal français, légende des classes, message d'état |
| 10 | P2 | Administration | Liste des sessions MS07 non bornée (50 lignes, tous les jetons de service avec « Révoquer ») ; comptes de qualification désactivés (`l15b-qa-*`) encombrants | `admin-admin` | pagination, filtre « mes sessions », masquer les comptes désactivés |
| 11 | P2 | Assistant IA | Conversations de qualification (« Annulation L15 bis », « Qualification portail ») en tête de liste | `admin-assistant` | filtre par date ou archivage |
| 12 | P2 | Tous | Page de connexion : le pictogramme de marque est absent (texte seul) alors que la barre latérale l'affiche | `00-login` | vérifier le contraste du logo sur fond sombre |
| 13 | P2 | Vue d'ensemble | Source par défaut « Qualification » : le tableau de bord est vide au premier affichage (« — », graphique à zéro) | `admin-dashboard` | message d'état explicite ou source par défaut adaptée au rôle |
| 14 | P2 | Libellés | Mélange français et anglais : « Quality Intelligence », « Data Studio », « ML Studio », « Active Learning », noms de rôles en `snake_case` (`data_engineer`, `ml_engineer`, `quality_manager`) | `admin-admin`, `admin-history` | décision de nomenclature (garder les noms propres anglais, traduire les valeurs) |
| 15 | P2 | Technique | La page « Inspection en direct » reste montée sur toutes les pages (ses boutons Webcam / Arrêter sont dans le DOM partout) : voulu pour garder le flux actif, mais pollue l'accessibilité et les tests | tous | exposer `aria-hidden` ou démonter hors de la page |

## Boutons et données fictives (T4)

- Aucun bouton mort détecté sur les 11 pages : les boutons désactivés (`Analyser l'image`, `Arrêter`, `Détecter les pièces`) le sont par état (aucune image ou aucune source), pas par défaut de câblage.
- Aucune donnée fictive affichée comme réelle : la source « Qualification » est étiquetée, les sessions vidéo portent « SIMULATION » ou « Physique non vérifiée », les modules prédictifs affichent « Expérimental · non qualifié », « Simulation », « NO-GO », « Promotion interdite ».
- Une seule erreur HTTP côté navigateur sur les 11 pages (le 404 du défaut 7). Aucune erreur de console autre.
- Limites de cet audit : je n'ai déclenché aucune action modifiant des données (pas d'analyse, de création de compte, de publication ni d'envoi à l'assistant). Je n'ai pas examiné visuellement les captures Historique et ML Studio (seulement leur absence d'erreur et de clé brute), ni testé le flux webcam réel.
