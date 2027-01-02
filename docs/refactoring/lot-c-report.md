# LOT C — CORR.10 à CORR.12 (candidat, non déployé)

Base : LOT B `921af4ba`, portail net19 inchangé, MS06 net16 inchangé. Aucun déploiement, aucun push.

## CORR.10 — Assistant IA

**Cause racine.** MS06 ne laissait au modèle (Qwen3-VL 2B, 128 jetons) que le choix des outils ; la réponse était une phrase générique (« N éléments renvoyés »). La projection des modèles supprimait les métriques, les listes étaient plafonnées à 12 lignes (16 modèles existent) et l'interface ne déléguait qu'un seul service par question.

**Correction (sans nouveau LLM, RAG ni framework agentique).**
- `narrative.py` (nouveau) : rédaction déterministe en français à partir des seuls faits vérifiés, avec tableaux, causes, actions, limites ; fixtures QA exclues et comptées ; Screw toujours en revue humaine ; « sous le seuil » n'est jamais une conformité ; prévision insuffisante = abstention.
- `tools.py` : résumé des preuves du registre (AUROC, rappel, FPR, P95, objectifs, candidat, qualification) ; 40 lignes au lieu de 12.
- `assistant.py` : complétion du plan par les mots de la question (plusieurs sources par question, arguments du modèle conservés) ; image : observations visuelles, jamais d'identité produit ni de défaut ; sans produit, aucun modèle spécialisé n'est lancé et le texte le dit ; avec produit, résultat spécialisé (score, seuil).
- `contracts.py` : champs `tables` et `observations` (compatibles, valeurs par défaut vides).
- Interface : paragraphes, tableaux, sections Observations / Hypothèses (non établies) / Recommandations / Limites en français, **preuves techniques repliées** (données, sources, SHA-256), option « Toutes les sources autorisées » par défaut, sélecteur de produit pour les images.

**Les cinq questions.** Q1, Q2, Q4 et Q5 ont été rejouées sur les **données réelles de la pile** (réponses réelles de MS04, MS05 et MS01 enregistrées, passées par les vraies projections de MS06) : tableaux produits/modèles avec AUROC, comparaison Bottle, 3 alertes avec cause et ancienneté, 40 inspections dont 16 prioritaires. Q3 (image) est couverte par un test avec un modèle de vision simulé.
**Réserve : aucune question n'a été posée au Qwen3-VL réel**, car MS06 net16 tourne encore l'ancien code. La planification par le modèle et la qualité de sa description d'image restent à constater après reconstruction de MS06.

Constat utile : les 40 inspections récentes n'ont aucun verdict humain ; l'assistant le dit.

## CORR.11 — Provenance et cohérence
Bandeau repliable « Réserve de provenance des inspections historiques » sur Vue d'ensemble, Historique et Quality Intelligence (`notes.ts`) : ré-analyses de qualification enregistrées comme « opérationnelles » sans marqueur de source, aucune donnée supprimée ni reclassée, simulation et physique non vérifié comptés à part, jamais de conformité confirmée, Screw et qualité prédictive restreints. Vérifié pour trois rôles.
**Non fait :** la séparation fiable demande un marqueur d'origine côté MS01 ou MS05.

## CORR.12 — Administration
- Matrice RBAC : 18 permissions × 6 rôles, groupées par domaine, votre rôle surligné (remplace six listes dépliantes).
- Nouveau panneau **Clés d'API** (réservé `users:manage`) : préfixe, identité technique, portées, expiration, dernier usage, état, révocation confirmée. Le secret n'est jamais affiché (0 secret détecté dans la page).
- Confirmations ajoutées : révocation de session, changement de rôle, révocation de clé (la désactivation de compte en avait déjà une).
- Permissions vérifiées avec l'administrateur, le responsable qualité et le lecteur : matrice et clés visibles seulement pour l'administrateur.
**Réserve : aucune opération d'écriture n'a été exécutée** (création, rôle, révocation de session ou de clé) : aucune pile MS07 isolée n'a été montée dans ce lot. Les écrans de confirmation sont relus dans le code, pas exercés. Création et rotation de clés restent à faire par l'API.

## Vérifications
- Frontend : `tsc` 0 erreur, 80 tests sur 80 (5 nouveaux), build réussi.
- MS06 : 44 tests sur 47 ; les 3 échecs sont des tests PDF qui lancent un sous-processus isolé ne trouvant pas `pypdf` dans mon environnement de test assemblé à la main (le test PDF non modifié `test_pdf_reader` échoue de même) ; `ruff` propre. À rejouer dans l'image officielle.
- Chrome (TLS strict, candidat servi contre la pile réelle) : 0 erreur de console, 0 réponse 5xx pour les rôles administrateur, lecteur et responsable qualité. Les réponses de l'assistant ont été **rejouées** par interception (aucune conversation créée).
- 35 fichiers gelés identiques ; 24 conteneurs sains. Les 150 scores ne sont pas rejoués (consigne).
- Captures : `docs/refactoring/lot-c/`.

## Services à reconstruire pour le déploiement final
1. **MS06** (assistant) : code modifié.
2. **Portail** (frontend) : code modifié.
Inchangés : MS01 à MS05, MS07, registre, workbench.
