# L16.F.D — Clôture des réserves de L16.F.C

Base `45bf27bc`. Les mesures ci-dessous ont été faites **sur la pile principale en net15**, en lecture seule, avec le
lanceur existant `docker/migration/qualify_main.py` (aucun déploiement, aucune donnée opérationnelle modifiée). Les clients de mesure
sont dans `docker/net4/ws_probe.py` et `docker/net4/verify_pdf_concurrent.py`. Les preuves brutes sont dans `evidence/l16fd/` (non suivi par Git).

## T1 — Échecs WebSocket à trois flux

Les trois constats sont distincts.

1. **Fermeture 4401 : comportement voulu, pas un défaut.** Après 6 s (`MS02_REAUTH_MAX_S`), MS02 ferme avec 4401 tout flux qui n'a pas
   renouvelé son jeton (borne de révocation de DEP.3A.2). Les clients de mesure précédents (dont `verify_video_metrics.py`) ne renouvelaient pas :
   la plupart des « erreurs » de L16.F.C viennent de là. Avec renouvellement (refresh MS07 puis `action: refresh`), aucun 4401.
2. **`analysis_capacity_reached` : saturation contrôlée.** Le plafond partagé de 2 analyses simultanées renvoie une erreur explicite par image et
   garde le flux ouvert ; ce n'est pas une erreur technique.
3. **Échec de poignée de main (« no valid HTTP response ») : rare, cause non démontrée.** Constaté 4 fois sur environ 110 démarrages de flux
   dans des essais à trois flux en pile principale (1 ou 2 flux : 0 sur environ 10 ; poignées de main seules sans analyse : 0 sur 180). Il survient après **8,007 s**, soit exactement
   `client_header_timeout 8s` de la passerelle : nginx n'a pas reçu l'en-tête HTTP complet. Rien dans le journal nginx (niveau `warn`) ni dans MS02, qui n'a pas vu la
   connexion. Il existe aussi avec MS02 net14. La cause (démarrage d'un flux pendant que deux autres analysent, contention du client de test ou du proxy) n'est pas prouvée.
   **Aucune correction** n'est faite, conformément à la consigne « uniquement les défauts démontrés ».

### Matrice cadencée (renouvellement actif, 40 images par flux, simulation)

| Cadence | Flux | FPS effectif par flux | P50 / P95 (ms) | Erreurs d'analyse (saturation) | Échec technique |
|---|---|---|---|---|---|
| 5 | 1 | 5,0 | 148 / 255 | 0 | 0 |
| 5 | 2 | 4,6 à 4,7 | 200 à 204 / 312 à 328 | 0 | 0 |
| 5 | 3 | 4,6 à 4,8 (2 flux) | 205 / 275 à 315 | 0 | 1 poignée de main (8 s) |
| 8 | 1 | 6,9 | 137 / 211 | 0 | 0 |
| 8 | 2 | 3,4 | 273 à 289 / 481 à 484 | 0 | 0 |
| 8 | 3 | 0,4 / 3,7 / 4,7 | 10 à 201 / 141 à 318 | 38 / 15 / 0 sur 40 | 0 |
| non cadencé | 3 | 2,4 à 5,9 | 10 à 186 / 19 à 324 | 9 à 28 sur 30 | 0 |

Lecture : à 5 FPS, 1 ou 2 flux sont servis sans perte ; à 8 FPS, deux flux tiennent environ 3,4 FPS chacun et trois flux saturent les deux emplacements d'analyse
(répartition inégale entre flux, comme mesuré en L16.F.B). RAM libre pendant les mesures : 5,2 à 5,6 Gio (seuil exceptionnel non atteint).

## T2 — Lectures PDF via l'API réelle MS06

- **Quatre lectures simultanées** (2 comptes autorisés × 2 conversations) : 1 acceptée (201, 12,6 s, modèle froid), 3 refusées proprement (429 `assistant_capacity_reached`).
  C'est voulu : MS06 traite **un tour à la fois** (`BoundedSemaphore(1)`) et la lecture du PDF a lieu à l'intérieur du tour.
  Les lectures parallèles réelles n'existent donc que dans les tests unitaires (4 lectures, 0,34 s au maximum).
- **Quatre lectures successives** : 4 × 201, 2,6 à 3,1 s chacune, chaque réponse contient son propre marqueur et aucun marqueur étranger.
- **Isolation** : un autre compte lit la conversation d'autrui : 404 (4 sur 4) ; l'historique n'expose aucun marqueur étranger.
- Seuls `quality_manager` et `admin` peuvent créer une conversation (403 pour les quatre autres rôles).

## T3 — Vulnérabilités Trivy résiduelles (rien masqué, rien modifié aveuglément)

| Image | CRITICAL | HIGH | Corrigeables | Nature |
|---|---|---|---|---|
| MS02 net15 / MS06 net15 | 2 (`libsqlite3-0` CVE-2025-7458, `zlib1g` CVE-2023-45853) | 25 | 5 | 20 paquets Debian 12 sans correctif disponible ; 5 copies **embarquées dans `pip`** (msgpack ×2, urllib3 ×2, setuptools) |
| Portail net15 | 0 | 9 | 9 | `busybox`, `busybox-binsh`, `ssl_client` (3 CVE busybox corrigées en r32, r33, r35) |

- **Exposition réelle** : les services Python tournent dans `/opt/venv`, qui ne contient ni msgpack ni urllib3 (vérifié : `ModuleNotFoundError`) ; les copies vulnérables ne sont chargées que par `pip`,
  absent du chemin d'exécution. Les CVE Debian (sqlite, zlib, libc, ncurses…) concernent des bibliothèques système sans correctif amont ; les conteneurs n'exposent que le port interne derrière la passerelle, tournent sans root, sans
  accès à des fichiers fournis par un attaquant hors des validations d'entrée (PDF lu dans un sous-processus à budget borné).
- **Mesures compensatoires existantes** : utilisateur non root, réseau interne, passerelle TLS avec limitation de débit, JWT à audience, `pip` non invoqué à l'exécution.
- **Correction candidate prouvée, non déployée** : `services/visionquality-frontend/Dockerfile` met à jour uniquement `busybox`, `busybox-binsh` et `ssl_client` (image `vq360-frontend:fd-candidate`) :
  Trivy passe de 9 HIGH à **0 HIGH** (1 MEDIUM), l'image démarre. Son déploiement exige votre autorisation (pas de déploiement correctif sans GO).
- **Piste pour MS02/MS06** (non faite) : retirer `pip` de l'image d'exécution supprimerait les 5 constats corrigeables ; à qualifier avant tout changement.

## T4 — Matrice pédagogique

`docs/pedagogical-compliance.md` : ligne 9 complétée (job `infrastructure` Terraform/Kustomize) et note L16.F.B–F.D avec les preuves et réserves. Aucun statut modifié :
les statuts de la matrice n'ont pas changé depuis L16.5B et aucune exigence n'a été requalifiée.

## T5 — Non-régression (après nettoyage)

24 conteneurs sains, `l15c_stack.py check` OK, 11/11 cibles Prometheus, 35 fichiers gelés identiques, 150 scores identiques (écart 0, décisions 150/150) ;
47 tests frontend ; ruff propre sur les nouveaux scripts. Données et permissions inchangées.

## T6 — Archivage et nettoyage

- Preuves : `evidence/l16fd/` (matrices WebSocket, clients de mesure, journaux de qualification isolée, JSON Trivy).
- Supprimés après vérification (préfixe `vq360q15`, aucun conteneur ne les utilisait, aucun lien avec la pile principale `vq360-l15*`) :
  12 volumes `vq360q15-*`, le réseau `vq360q15-services`, 11 étiquettes d'image `:q15` (alias ; les images `net*` restent) et le dossier d'état temporaire de la pile isolée (clés TLS jetables).
- **Non touchés** : volumes et conteneurs principaux, sauvegarde `VisionQuality-Backups/pre-l16fc-20261231`, images `net14` / `net12` de rollback.

## Verdicts

| Tâche | Verdict |
|---|---|
| T0 | GO |
| T1 | GO partiel : 4401 et saturation expliqués et mesurés ; cause de l'échec rare de poignée de main (8 s) non démontrée |
| T2 | GO (le parallélisme réel est limité à 1 par conception ; 3 refus propres) |
| T3 | GO : analyse faite, correctif candidat pour le portail prêt et non déployé |
| T4 | GO |
| T5 | GO |
| T6 | GO |
| T7 | GO |

## Décisions à prendre

1. Déployer le portail avec la mise à jour `busybox` (0 HIGH au lieu de 9) ?
2. Qualifier le retrait de `pip` des images MS02/MS06 (5 HIGH corrigeables) ?
3. Poursuivre l'enquête sur la poignée de main à 8 s (journal nginx en niveau `info`, capture réseau) ou l'accepter comme rare et sans impact sur la sécurité ?
