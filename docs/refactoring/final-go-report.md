# FINAL-GO / FINAL-GO.2 / FINAL-GO.3 — Levée des réserves fonctionnelles

## Verdict de clôture (accepté par le propriétaire)
- **12/12 modules fonctionnellement validés, chacun dans son périmètre.** Un module validé n'est ni une qualification scientifique ni une validation physique.
- **Inspection en direct : GO en simulation mono-flux.** La capacité multi-clients est **partiellement qualifiée** : deux flux tiennent, trois flux saturent de façon contrôlée et la poignée de main WebSocket échoue parfois (voir plus bas).
- **Le développement fonctionnel est clos et la version actuelle est gelée** : portail `vq360-frontend:net21`, MS06 `vq360-ms06:net22`, autres services inchangés ; 35 fichiers gelés identiques. Aucune nouvelle phase n'est ouverte.
- **Réserves conservées**, détaillées plus bas : qualité prédictive en NO-GO scientifique ; Screw en revue humaine obligatoire ; 150 scores non rejoués ; approbation ML Studio non rejouée ; script corrigé `l16fg_browser.py` non réexécuté ; aucune validation physique ; provenance des inspections historiques non séparable.

Déployé : MS06 `vq360-ms06:net22`, portail `vq360-frontend:net21` (déjà en place, aucun redéploiement dans FINAL-GO.2).
Retour arrière : `L15C_PORTAL_TAG=net20 L15C_ASSISTANT_TAG=net20 python services/visionquality-frontend/deploy/l15c_stack.py up ms06 portal`.

## Infrastructure (FINAL-GO.2)
- **Réseaux Docker** : 74 réseaux, 59 `vq360*`. Seuls 8 n'avaient **aucun conteneur, même arrêté**. Un seul occupait une plage du pool par défaut : `vq360-dev_default` (172.19.0.0/16, créé le 2026-12-09, aucune référence dans le dépôt). Il a été supprimé. Les 7 autres (sous-réseaux 10.x fixes) n'auraient rien libéré et sont conservés ; les réseaux avec conteneurs arrêtés (historiques) sont conservés. Le pool reste quasi saturé (un seul `/16` libre) : les piles isolées utilisent donc des sous-réseaux explicites (`VQ360_CI_SUBNET`, `VQ360_SUBNET_BASE`). Aucun `prune`.
- **RAM** : pile isolée `vq360q17` (outil suivi `docker/net4/net4.py`, images existantes réétiquetées `:q17`, sans reconstruction), démarrée à 8,06 Gio libres ; minimum observé 4,36 Gio, jamais sous 3 Gio. La suite PostgreSQL de MS07 a démarré à 4,96 Gio (0,04 Gio sous le seuil exceptionnel de 5 Gio).
- **Nettoyage** : conteneurs, 11 volumes `vq360q17-*`, réseau `vq360q17-services` et 10 étiquettes `:q17` supprimés (par nom exact, après vérification qu'aucun conteneur ne les utilisait). Le dossier `evidence/q17/state` (secrets jetables, ignoré par Git) est conservé.

## Matrice des 12 modules
| # | Module | Verdict | Scénarios exécutés et preuves |
|---|---|---|---|
| 1 | Vue d'ensemble | GO (acquis) | CORR.1/1bis ; non rejoué ici, inchangé |
| 2 | Catalogue produits | GO (acquis) | LOT A ; inchangé |
| 3 | Inspection image | GO (acquis) | LOT A ; Screw en revue humaine, aucune conformité affirmée |
| 4 | Inspection en direct (simulation) | **GO en simulation mono-flux** ; capacité multi-clients partiellement qualifiée (voir FINAL-GO.3) | Chrome, TLS strict, pile principale : 60 réponses de suivi, 0 erreur, renouvellement de jeton accepté, 0 image abandonnée, 1 session, aucune conformité affirmée (abstentions « pièce trop petite », « identité de la pièce non confirmée »), bandeau SIMULATION, superposition retirée à l'arrêt, session enregistrée dans MS01 et visible dans l'historique avec le badge SIMULATION, flux classique inchangé. `live-tracking-report.json` |
| 5 | Historique et révisions | **GO** | Pile isolée : 20 inspections créées par `operator`, 17 révisions par `quality` (compte distinct, `revision` 1, auteur tracé) ; `operator` refusé (403) ; rejeux refusés (409) ; relecture persistante ; MS05 évalue 7/5 étiquettes. Les étiquettes sont des étiquettes de **qualification** (vérité terrain MVTec), pas des revues humaines. `docs/refactoring/final-go/labels-run.json` |
| 6 | Active Learning (export d'annotations) | **GO** | Export visible pour `quality`/`admin` seulement ; fichier `annotations-vq360.json`, 7 annotations, aucun secret. `l16ff-browser-q17.json` |
| 7 | Quality Intelligence | **GO** | Dérive : *insuffisante* (fenêtre vide), *détectée* (Evidently, visuel 5/5 colonnes, score, décision, p = 2,9e-17), *stable* après re-baseline (0 colonne). Prévision : *évaluée* en **simulation** (MAE 0,033 contre 0,0375 pour la persistance), *données insuffisantes* sur l'opérationnel. Données contrôlées, source étiquetée |
| 8 | Qualité prédictive | **GO fonctionnel** ; NO-GO scientifique conservé | `verify_predictive.py` : 30 contrôles, 0 échec (refus anonymes, RBAC, abstention, Screw jamais éligible, source de qualification non production, cycle Prefect sans alerte) |
| 9 | Data Studio | **GO** | Import : Pandera validé, version DVC `3d089aa4…` ; archive invalide refusée avec message ; publication par le publisher HTTPS : POST 200, deuxième publication sans doublon ; filiation `99a94932…` → `5a0c219f…` (2 versions). Visibilité par rôle conforme. Limite : les couches Bronze et Silver ne sont pas exposées par l'API MS03. Le script L16.F.G cherche un panneau renommé au LOT B et échoue ; remplacé par un parcours direct |
| 10 | ML Studio | **GO** | Produit de qualification `qa_l15_323265`, interface : déploiement v1, v2, rollback v1 (générations 1 à 3). `qa_l15_c3a4d9` par l'API : `viewer`, `operator`, `ml`, `quality`, `data` refusés (403), génération périmée (409), l'inférence change de version puis revient avec SHA et score identiques. Screw : badge NO-GO et aucun bouton de déploiement. Réserve : l'approbation d'une version « évaluée » n'est pas rejouée (toutes les versions QA sont déjà approuvées, 409 `invalid_transition`) |
| 11 | Assistant IA | **GO** | Qwen3-VL réel, 7 questions, sources, 0 fuite de fixture ; « état des lieux du produit Bottle » corrigé (MS06 net22) |
| 12 | Administration | **GO** | MS07 réel, interface : création de clé (identité technique, portée), échange JWT 200 (300 s, sans refresh), remplacement (ancienne clé valable pendant le délai de grâce, nouvelle valable), révocation (401), secret jamais dans le DOM après fermeture ni dans la console, panneau invisible pour `viewer` et `quality`. Expiration, limites et audit : suite PostgreSQL MS07, 51 réussis (dont 10 sur les clés). `api-keys-real-isolated.png` |

## FINAL-GO.3 — Inspection en direct, sélecteurs, rejeu des scores

### T1 — Secrets temporaires
`evidence/q17/state` ne contenait que des secrets, secrets de service et certificats TLS jetables de la pile `q17` supprimée (aucun fichier suivi par Git). Supprimé. Les preuves non sensibles (`labels-run.json`, `rollback-results.json`, rapports navigateur) sont conservées.

### T2 — Inspection en direct (pile principale, simulation uniquement, aucun redémarrage)
| Scénario | Résultat | Preuve |
|---|---|---|
| Démarrage, arrêt, suivi multi-objets | 60 réponses, 0 erreur, 12 pistes confirmées sur 60 images (le pack rejoue 4 photos en boucle : chaque passage recompte, limite connue) | `live-tracking-report.json`, `tracking-simulation.png` |
| FPS et latence réellement traités | 1 flux à 5 img/s : 4,4 img/s, P50 216 ms, P95 350 ms ; 2 flux : 3,3 à 3,4 img/s, P95 486 à 583 ms ; 1 flux à 8 img/s : 4,0 img/s, P95 665 ms (pile chargée : RAM libre 5,5 Gio, charge CPU ~15 sur 12 cœurs) | `ws_probe.py paced` |
| Saturation et images abandonnées | 3 flux à 8 img/s : erreur explicite `analysis_capacity_reached` (10, 11 et 59 images sur 60), le flux reste ouvert, aucun échec technique. Le partage des 2 emplacements d'analyse est inégal (un flux presque affamé) : comportement de saturation contrôlée, pas un défaut constaté ; pas d'équité garantie | idem |
| Renouvellement de jeton | 2 à 4 renouvellements par flux, 0 fermeture 4401 ; sans renouvellement, `reauth_requested` à 2,9 s puis 4401 | idem, `verify_tracking.py` (ancien client non adapté) |
| Révocation | session révoquée (204) : le renouvellement est refusé (401) en 0,05 s ; un client qui ne renouvelle pas est coupé (4401) 2,2 s après la révocation (borne MS02 : 6 s) | `revoke_probe.py.txt` |
| Interruption et reconnexion | coupure brutale du socket puis nouvelle connexion : 10 images suivies ; reconnexion après révocation : 15 images suivies. Le portail n'a pas de reconnexion automatique : il affiche « Flux WebSocket interrompu » et l'opérateur relance | idem |
| Persistance des sessions | session enregistrée dans MS01 (« rejouable sans doublon »), visible dans l'historique (10 lignes, origine Simulation). **Reprise après redémarrage de MS01/MS02 non rejouée** (exigerait de redémarrer la pile principale, non autorisé) ; elle a été qualifiée en L15C.4C | `verify_video_restart.py` |
| Simulation et physique non vérifiée | bandeau « SIMULATION… ce n'est pas une validation physique », badge SIMULATION, filtre d'origine, aucune session « opérationnelle » | rapport de suivi |
| Abstention et restrictions | tous les résultats s'abstiennent ou signalent ; aucune conformité ; périmètre `experimental_not_qualified` | rapport de suivi |

**Limite restante : échec de poignée de main WebSocket avec trois clients simultanés.** Reproduit : 4 échecs sur 36 démarrages à 3 flux (11 %) dans un même processus, puis 1 sur 30 avec 3 processus séparés (3 %). Toujours « did not receive a valid HTTP response » après 8,007 s, soit la valeur de `client_header_timeout 8s` de la passerelle. Éliminé par les mesures : le fil d'exécution du client (des processus séparés échouent aussi), MS02 (il ne voit jamais la connexion), TLS et HTTP en général (300 requêtes TLS brutes sous charge : 0 échec, maximum 97 ms). **La cause n'est pas démontrée.** La charge élevée de la machine (environ 15 sur 12 cœurs) et la limite de la passerelle à 1 CPU et 1 worker ont été observées en même temps que les échecs ; aucune expérience n'a établi un lien de causalité, et ces éléments ne doivent pas être lus comme la cause. Aucun correctif appliqué : la cause n'est pas prouvée, un correctif exigerait de modifier et redémarrer la passerelle, et le portail n'ouvre qu'un flux par onglet (aucun échec constaté avec 1 ou 2 flux). Périmètre qualifié : simulation mono-flux ; deux flux simultanés tiennent environ 3,3 images/s chacun ; à trois flux, saturation contrôlée et échec de poignée de main possible.

### T3 — Réserves de validation
- `l16fg_browser.py` : sélecteur obsolète corrigé (« Versions publiées » n'existe plus ; lecture de la chronologie et du bloc « Résultat de la publication »). **Corrigé mais non rejoué** : aucune pile isolée n'est démarrée.
- `tracking_browser.py` : sélecteur de l'historique (le bouton porte l'identifiant court) corrigé et option `--strict` ajoutée (pile principale, sans contournement de certificat) ; rejoué avec succès en TLS strict.
- Sélecteur « Révoquer » ambigu : il n'existait que dans mes scripts jetables (le bouton de session était cliqué au lieu de celui de la clé). Les scripts conservés (`keys_real_isolated.py.txt`, `keys_ui_mock.py.txt`) limitent le clic à la ligne de la clé. Aucun script suivi du dépôt n'était concerné.
- Approbation ML Studio avec une version QA non approuvée : **non rejouée, fixture adaptée indisponible**. Les 7 modèles de qualification du registre sont `APPROVED` ou `DEPLOYED`, aucun n'est `EVALUATED`.
- **Rejeu des 150 scores : non exécuté.** Références retrouvées : `docs/refactoring/dep2c/ref150-after.json` (bottle 42, metal_nut 44, screw 64, scores, décisions et latences ; comparaison antérieure : écart maximal 0,0, accord 150/150). Procédure : soumettre chaque image `datasets/<produit>/train/good/<n>.png` à `POST /ms02/v1/products/<produit>/analyses?visuals=false` avec un JWT `vq360-ms02` via la passerelle (`docker/migration/qualify_main.py` fournit les montages `/ds`, `/out`), puis comparer `raw_score`, `above_threshold` et la décision. Le script de rejeu lui-même n'est **pas suivi par Git** (seul un journal `q15score.log` reste dans `evidence/l16fd/`) ; il faudrait le réécrire. RAM libre mesurée : 6,64 Gio puis 7,14 Gio, sous les 8 Gio exigés.

### Écart RAM de la qualification précédente
La suite PostgreSQL de MS07 (`tools/ci/ms07_postgres.py`) a démarré avec 4,96 Gio libres, soit 0,04 Gio sous l'exception de 5 Gio accordée ; ce seuil n'a pas été vérifié avant le lancement. Elle a réussi (51 tests), n'a laissé aucune ressource et aucun problème mémoire n'a été observé.

## Non-régression
35 fichiers gelés identiques ; 24 conteneurs sains ; 11 cibles Prometheus sur 11 ; `check` ok ; autres projets inchangés. Tests : frontend 81, MS06 51, MS07 PostgreSQL 51, MS01 15, MS03 163, MS05 36, MS04 6.
**150 scores non rejoués** : RAM libre inférieure à 8 Gio (voir FINAL-GO.3) et script de rejeu non suivi par Git.

## Réserves scientifiques et techniques
- **Qualité prédictive** : NO-GO scientifique conservé (validée fonctionnellement, jamais qualifiée ; aucun modèle promu).
- **Screw** : `predictive_no_go`, revue humaine obligatoire ; aucune vis n'est jamais déclarée conforme.
- Un score sous le seuil n'est jamais une conformité ; une pièce détectée n'est pas une pièce conforme.
- **150 scores non rejoués** (RAM libre sous 8 Gio, script de rejeu non suivi par Git ; références dans `docs/refactoring/dep2c/ref150-after.json`).
- **Approbation ML Studio non rejouée** sur une version non approuvée (aucune fixture `EVALUATED`).
- **`l16fg_browser.py` corrigé mais non réexécuté** (aucune pile isolée démarrée).
- **Reprise des sessions vidéo après redémarrage** de MS01/MS02 non rejouée dans cette phase (qualifiée en L15C.4C).
- **Validation physique** : aucune. La simulation rejoue des photos de jeux de données autorisés ; aucune caméra, aucun convoyeur ni pièce réelle. La collecte webcam physique reste en attente.
- **Provenance historique** : Des inspections historiques, dont des ré-analyses de qualification de décembre 2026, sont enregistrées comme « opérationnelles » sans marqueur d'origine ; elles ne peuvent pas être séparées de façon fiable sans un marqueur côté MS01 ou MS05. Rien n'a été supprimé ni reclassé.
- Étiquettes de qualification distinctes des revues humaines ; WebSocket à trois clients non résolu ; CVE Debian sans correctif documentées.

## Incident de test
Mon premier script de contrôle a cliqué par erreur sur « Révoquer » d'une session `ms06` au lieu de la clé ; seules deux sessions créées par mes propres connexions de test ont été révoquées (aucune session réelle touchée).
