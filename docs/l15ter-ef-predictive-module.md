# L15ter.E/F — Module de qualité prédictive expérimental (MS05 + portail)

Statut: **expérimental, non qualifié, non promouvable.** Développé et qualifié en pile isolée (`vq360-net4-*`, images `:net10`). **La pile principale n'a pas été modifiée** (MS05 et portail y restent en `:net9`); le déploiement attend votre GO. Aucun entraînement, aucun ajustement de seuil, aucun second regard sur le test, aucune promotion, aucun push.

## Ce qui a été ajouté
- **MS05 `predictive.py`**, deux sources strictement séparées:
  - **Paquet synthétique scellé** (`data/l15ter_bundle.json`, SHA-256 `ad207a56…`): résultats de L15ter.C/D, `origin=synthetic`, `promotable=false`. Chargé après contrôle d'intégrité; refusé (503) s'il est altéré ou marqué promouvable. Généré de façon reproductible par `ml/l15ter/export_bundle.py` (même empreinte à chaque export).
  - **Règle de référence B2** (taux d'inspections signalées sur 24 h, seuil 0,364 calibré uniquement sur la validation synthétique) appliquée aux faits réels de MS01, **uniquement si les données sont éligibles**: source opérationnelle, produit autorisé (jamais Screw), au moins 20 inspections sur 24 h et 14 jours d'historique. Sinon, **abstention** avec ses motifs. Le résultat porte toujours `qualified=false`, `automatic_action=none` et ne dit jamais « conforme ».
- **API** (JWT utilisateur avec `quality:read`; les identités de service sont refusées): `GET /v1/predictive/experiment`, `GET /v1/predictive/reference`, `GET /v1/predictive-reports`. Routes ajoutées à la liste blanche de la passerelle.
- **Prefect**: tâche `experimental-predictive-quality` dans le cycle existant. Par périmètre (produit, source): règle B2 ou abstention, plus surveillance Evidently des distributions des entrées (taux de drapeaux, marge de score, luminosité; moitié ancienne contre moitié récente, 24 heures minimum par moitié). **Idempotente par exécution**, **aucune alerte** (le module n'appelle jamais `raise_alert`).
- **Portail**: entrée « Qualité prédictive » (permission `quality:read`).
  - Panneau « Données réelles · référence B2 »: badge de la source, abstention et motifs lisibles, éligibilité chiffrée, surveillance Evidently du dernier cycle.
  - Panneau « Expérience synthétique », badge **Simulation** et bandeau « SIMULATION — données exclusivement synthétiques »: décision NO-GO, comparaison des sept modèles avec IC95, motifs de non-promotion, courbe précision-rappel, importances SHAP, calibration, robustesse (control-0, stress-B), runs MLflow avec leurs identifiants, empreintes des artefacts.

## Séparation simulation / production
Le paquet est toujours étiqueté `synthetic` et n'alimente aucun KPI ni aucune alerte. Les données réelles ne sont jamais mélangées à ces résultats; la source `qualification` (laboratoire) est traitée comme hors production et s'abstient. Aucune valeur « simulation » n'est acceptée comme source côté API (422).

## Tests
- **MS05:** 24 tests (15 existants, 9 nouveaux): scellé et refus de paquet altéré ou promouvable, abstentions (historique, fenêtre, Screw, qualification), calcul éligible, détection d'un décalage par Evidently, idempotence du cycle, absence d'alerte, 401/403 (anonyme, jeton inconnu, rôle sans droit, identité de service), validation des entrées, 503 sur paquet cassé. Ruff propre.
- **Portail:** 38 tests Node (33 existants, 5 nouveaux), typage et construction réussis.
- **Pile isolée via la passerelle réelle, JWT réels** (`docker/net4/verify_predictive.py`): 30 contrôles sur 30 (refus anonyme et mauvaise audience, RBAC par rôle, paquet scellé, abstentions, un cycle Prefect réussi qui écrit des rapports sans alerte). Rôles autorisés en lecture: quality, admin, ml; refusés: viewer, operator, data.
- **Chrome réel** (`docker/net4/browser_predictive.py`, captures dans `evidence/l15ter/browser/`): panneau complet, 7 modèles, notices de simulation, abstention sur données réelles, aucun terme « conforme » dans le contenu, entrée invisible pour l'opérateur, aucune erreur JavaScript.

## Non-régression
19/19 conteneurs de la pile principale sains, `l15c_stack.py check` OK, 35 fichiers gelés identiques, images principales inchangées (`:net9`). Les 19 tests du pipeline L15ter ont passé après le redémarrage de Docker.

## Limites
- **MLflow:** les runs L15ter vivent dans le magasin local de l'hôte, pas dans le MLflow de MS04. MS05 sert un export vérifié (identifiants, étiquettes, comptes), pas une lecture en direct; aucun modèle n'est enregistré dans le registre.
- **TLS du navigateur:** le parcours Chrome ignore les erreurs de certificat (limite déjà documentée, validation stricte reportée à DEP.3).
- **Données réelles:** 0,46 jour d'historique et 0 inspection sur 24 h dans la pile isolée. Le chemin « éligible » est couvert par les tests unitaires, pas par la pile.
- **Textes en anglais:** les motifs de non-promotion et le sens de la règle viennent de l'API en anglais; le reste de l'interface est en français.
- **Résultat scientifique inchangé:** NO-GO. Aucun modèle n'améliore la règle simple de façon démontrable.
- **Prefect:** le cycle est qualifié en pile isolée; la pile principale n'exécute pas encore ce module.

## Déploiement principal (en attente de votre GO)
Reconstruire `vq360-ms05` et `vq360-frontend` en `:net10`, recréer MS05 (api, worker, prefect) et le portail, recharger la passerelle (nouvelle liste blanche), puis vérifier. Retour arrière: images `:net9` toujours présentes; aucune migration de base (le module ne crée aucune table).
