# L16.F.F — Clôture des derniers parcours fonctionnels (2026-12-31)

Base : `3844e247`, pile principale `net16` (non modifiée dans cette phase). Pile isolée `vq360q16` (RAM : exception 5 Gio, minimum observé 4,42 Gio, aucune suspension), supprimée à la fin après archivage.
Preuves : `evidence/l16ff/` (ignoré par Git).

## Verdicts

| Tâche | Verdict |
|---|---|
| T0 Exigences « L16.F.B2 » | GO sous réserve : ce libellé n'existe dans aucun document ; contrôlé contre L16.F.B, lacunes comblées ci-dessous |
| T1 Script d'amorçage QA | GO |
| T2 Données et modèles de qualification | GO |
| T3 Data Studio : importation, validation, export | GO |
| T3 Data Studio : publication par le portail | **NO-GO** (défaut reproductible) |
| T4 ML Studio : promotion, rollback, refus | GO |
| T5 WebSocket | GO (cause démontrée, côté client de test) |
| T6 Limites scientifiques affichées | GO sous réserve (correctif prêt, non déployé) |
| T7 Non-régression | GO |
| T8 Clôture | GO |

## T0
Les exigences de L16.F.B qui restaient sans preuve d'exécution dans le portail : importation et publication Data Studio, export des annotations, promotion et rollback depuis ML Studio. Elles sont reprises en T3 et T4. Aucune autre lacune identifiable.

## T1
`docker/net4/seed_predictive_qualification.py` exige `--volume`, n'accepte que `vq360q<N>-ms05_quality`, refuse le volume principal (`vq360-l15*`), l'ancien volume net4 et tout autre nom, vérifie que le volume existe (Docker n'en crée pas un vide), s'exécute hors réseau et sans privilèges. Tests : `docker/net4/test_seed_guard.py`, 6 tests et 12 sous-tests, dont l'appel Docker jamais atteint pour un volume refusé.
Le volume net4 touché par erreur en L16.F.E : 25 enregistrements non QA, 0 ligne QA, intégrité SQLite « ok ». Il contenait avant mon intervention des faits QA d'une phase antérieure (1 030 lignes), remplacés puis supprimés ; ils sont reproductibles par le script mais pas à l'identique. Cette correction figure aussi dans le rapport L16.F.E.

## T2
Aucun entraînement. Provenance dans `evidence/l16ff/provenance.json` : archive synthétique CC0 générée par `qualification.py` (20 images 64 × 64, SHA-256 consigné) ; modèles de qualification du produit `qa_l15_323265` (deux versions PatchCore approuvées lors de NET.5, marquées `fixture`). Ils ne sont déployables que parce que le registre **isolé** démarre avec `MS04_QUALIFICATION=true` (le registre principal reste à `false`).

## T3 — Data Studio (Chrome, rôles distincts)
| Fonction | Attendu | Observé | Verdict |
|---|---|---|---|
| Importation d'une archive valide | Pandera validé, version DVC, ligne « Synthétique » | version `3d089aa4…`, séparations evaluation 10 · train 5 · validation 5, badge « Synthétique », licence CC0-1.0 | GO |
| Archive non ZIP | refus visible, aucune ligne ajoutée | « La demande contient des valeurs non conformes. (release_validation_failed) », une seule version listée | GO |
| Formulaire d'importation par rôle | réservé aux rôles qui écrivent des jeux | visible pour data (qui a réalisé l'importation) et admin ; viewer, operator, quality n'ont pas la page ; ml la voit sans formulaire | GO |
| API d'importation sans droit | refus | sans jeton 401 ; viewer, operator, quality, ml : 403 | GO |
| Lecture des versions | réservée | viewer 403, data 200 | GO |
| Export des annotations | admin et quality seulement | bouton absent pour viewer et operator ; fichier `annotations-vq360.json`, 7 annotations, 5 105 octets, aucun secret | GO |
| Publication par le bouton « Publier » | transfert HTTPS vérifié | « Le service est momentanément indisponible (unavailable) » | **NO-GO** |

Cause de la publication : `publication_authorization` n'accepte qu'une requête en HTTPS et renvoie 503 « Secure publication listener unavailable » sinon. La passerelle envoie la route vers l'API en HTTP (`ms03-catalogue:8000`), jamais vers le service `publisher` HTTPS. Le chemin qui fonctionne est l'appel direct du `publisher` (qualifié en DEP.3A.3 et dans Kubernetes) ; le bouton du portail ne peut pas aboutir en l'état. Correction possible : router cette route vers le `publisher` en HTTPS (confiance dans la CA de session), ce qui change la passerelle et la pile principale. **Non faite, déploiement non autorisé.**

## T4 — ML Studio (produit `qa_l15_323265`)
- Contrôles par rôle : viewer, operator, data n'ont pas la page ; ml la voit sans aucun contrôle de déploiement ; quality voit « Approuver » ; admin voit « Déployer » et le retour arrière.
- Approbation d'une version déjà approuvée par quality : refusée proprement (« L'opération est en conflit avec l'état actuel », `invalid_transition`).
- Flux admin par l'interface : génération 1 (déploiement v1), 2 (v2), 3 (retour arrière vers v1). Vérifié par l'API : versions `6df22aef` (v1, DEPLOYED) et `454ad8d5` (v2, APPROVED), génération 3 = rollback vers `6df22aef`.
- Refus : sans jeton 401 ; viewer, operator, data, ml, quality : 403 `insufficient_permissions` ; génération périmée 409 `generation_conflict` ; version non éligible d'un produit réel (bottle) 409 `model_not_eligible` ; Screw 409 `model_not_eligible`, aucun contrôle de déploiement et badge « NO-GO scientifique » dans l'interface. Les déploiements de bottle sont inchangés.
- Hors périmètre : aucune inférence MS02 sur le modèle restauré dans cette phase (réalisée en NET.5).

## T5 — WebSocket (cause démontrée)
Journal nginx de diagnostic (`info`), instance temporaire à côté de la passerelle isolée : tous les échecs sont « client timed out while waiting for request » : la connexion est établie et **aucune requête n'est jamais reçue**. Le client Python `websockets` échoue (5 sur 240, 7 sur 180 en départs décalés, ≈ 2 à 4 %) ; un client WebSocket brut réussit 240/240 (101 à chaque fois) et Chrome 240/240 (ouverture maximale 125 ms) avec trois connexions simultanées. Les 5 échecs correspondent exactement aux 5 lignes du journal. Conclusion : le défaut vient du client de test Python, pas de nginx ni de MS02 ; le portail (Chrome) n'est pas concerné. Rien à corriger côté produit ; la réserve de L16.F.E est close. Capture réseau : aucun outil (`tcpdump`) dans l'image, remplacée par le journal et le client brut.

## T6 — Limites scientifiques
Déjà affichées : Screw (« NO-GO scientifique » et révision humaine obligatoire), qualité prédictive (« Expérimental · non qualifié », avis de simulation, décision exploratoire NO-GO), détection (« une pièce détectée n'est pas une pièce conforme »). **Manquaient** : la sensibilité au flou et à l'éclairage (anomalies) et les écarts de comptage sur objets multiples (détection). Ajout de deux notes de texte (`analysis-limits`, `detection-limits`), sans aucun seuil ni verdict modifié ; test portail 49/49. Image `vq360-frontend:net17` construite et qualifiée dans la pile isolée (note visible dans le résultat d'analyse et sur la page de suivi). **Non déployée sur la pile principale** (autorisation requise).

## T7 — Non-régression (pile principale `net16`)
24 conteneurs sains, `check` OK, 11/11 cibles, 35 fichiers gelés identiques, 150 scores identiques (écart 0, décisions 150/150). Tests : portail 49/49, protection du script 6/6, `ruff` sans erreur sur les fichiers modifiés.

## T8 — Nettoyage
Supprimés après archivage des preuves : 12 volumes `vq360q16-*`, le réseau `vq360q16-services`, 11 étiquettes d'image `:q16` (les images `net*` restent) et le dossier d'état temporaire (clés TLS et secrets jetables). Non touchés : pile principale, sauvegardes, images de rollback. Plancher de 8 Gio rétabli.

## Réserves et décisions
1. **Publication par le portail** : NO-GO tant que la passerelle n'achemine pas vers le `publisher` HTTPS. Souhaitez-vous cette correction (passerelle, déploiement principal) ?
2. **Notes de limites** (`net17`) : déployer sur la pile principale ?
3. Le client de test WebSocket Python doit être remplacé par le client brut ou Chrome pour les mesures futures.
