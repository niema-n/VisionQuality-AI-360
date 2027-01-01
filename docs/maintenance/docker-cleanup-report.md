# Rapport de nettoyage Docker (CLEAN.2)

Date : 2027-01-01 · Périmètre : **niveau 1 du plan** (`docs/maintenance/docker-cleanup-plan.md`), 28 images, et rien d'autre.

## 1. Résultat

**28 images supprimées sur 28, sans `--force`. Aucune conservée, aucune ambiguïté retenue.** Aucun conteneur, volume, réseau, cache de build ni image d'un autre projet n'a été touché.

| Mesure (`docker system df`) | Avant | Après | Écart |
|---|---:|---:|---:|
| Images (nombre) | 209 | 181 | −28 |
| Images (taille) | 81,15 Go | 72,68 Go | **−8,47 Go** |
| Images récupérables | 23,3 Go | 17,83 Go | −5,47 Go |
| Conteneurs | 133 | 133 | 0 |
| Volumes | 207 (26,13 Go) | 207 (26,14 Go) | 0 |
| Réseaux | 73 | 73 | 0 |
| Cache de build | 1 543 entrées, 90,96 Go | 1 543 entrées, 90,96 Go | 0 |

Le gain mesuré (**8,47 Go**) dépasse l'estimation du plan (≈ 6,7 Go récupérables). L'écart vient de la façon dont `docker system df` additionne les images, que mon calcul par couches exclusives ne reproduit pas exactement. La valeur de référence est la mesure ci-dessus.

Le champ « récupérable » du cache de build est passé de 17,45 Go à 24,99 Go sans que les 1 543 entrées ni la taille aient changé. Je ne l'ai pas modifié et je n'en ai pas établi la cause.

## 2. Vérifications

| Contrôle | Avant | Après |
|---|---|---|
| Conteneurs `vq360-l15*` sains | 24 / 24 | 24 / 24 |
| Cibles Prometheus | 11 / 11 | 11 / 11 |
| `l15c_stack.py check` | `ok` | `ok` |
| 35 fichiers gelés (SHA-256) | — | identiques, aucun ajouté, retiré ni modifié |
| Workbench `vq360-studio-workbench:net18` | en service | toujours `healthy`, image `e6c1d2be689f` |
| Étiquettes VisionQuality conservées (239) | — | **239 / 239 sur le même identifiant**, dont les 194 étiquettes protégées |
| Étiquettes des autres projets (62) | — | 62 / 62 inchangées |
| Étiquettes disparues hors de la liste | — | aucune |
| **150 scores de référence** | identiques (L17) | **NON REJOUÉS** |

**150 scores : non rejoués.** La RAM disponible était de 2,51 Gio au moment de la vérification, contre un plancher de 8 Gio pour une opération lourde. La suppression n'a touché aucune image utilisée par un conteneur et l'image d'inférence (`vq360-ms02:net16`) est inchangée, donc je ne prévois pas de différence. Mais ce n'est pas une preuve. À rejouer quand 8 Gio sont disponibles, ou avec une exception explicite.

Vérification préalable de chaque image (T2) : identifiant SHA-256 inchangé depuis le plan, aucune autre étiquette sur l'image, aucun conteneur actif ou arrêté, aucune référence exacte dans les fichiers suivis hors `docs/`. Six correspondances textuelles ont été examinées et écartées : `l12bis`, `l16` et `l12` désignent d'autres dépôts (`vq360-ms01:l12bis`, `vq360-ms06:l16`, `vq360-ms04-registry:l16`, `vq360-ms05:l12-test`), qui sont protégés et n'ont pas été touchés.

Changement étranger constaté : le conteneur `distracted_pasteur` a été remplacé par `vp-final-e2e`. Il appartient à une activité extérieure à ce projet (je n'en suis pas l'auteur) et n'a pas de lien avec ce nettoyage.

## 3. Images supprimées (28)

| Étiquette | Identifiant | Taille logique (Go) |
|---|---|---:|
| `visionquality360-data-engineering:l05-test` | `3ed8047e4a19` | 0,87 |
| `visionquality360-data-engineering:l051` | `f13ddf4855b8` | 0,82 |
| `vq360-frontend:fd-candidate` | `f1638195d2f8` | 0,10 |
| `vq360-frontend:l15ter-build` | `56e5612ec094` | 0,44 |
| `vq360-ms01:l16` | `de54c5c3a24f` | 0,31 |
| `vq360-ms02-l11:test` | `43c151167f28` | 4,48 |
| `vq360-ms02:l12bis` | `a1d47e21ff95` | 4,38 |
| `vq360-ms02:l16` | `25b0af2e0339` | 2,78 |
| `vq360-ms03:l16-test` | `8ff89eba5db0` | 0,87 |
| `vq360-ms04-l11:test` | `3de451bc3041` | 0,31 |
| `vq360-ms04:l12bis` | `106102650194` | 0,28 |
| `vq360-ms05-probe:latest` | `c50138626022` | 1,40 |
| `vq360-ms05:l12` | `b4bdf48f002b` | 2,40 |
| `vq360-ms05:l12bis-test` | `68e2c3ec6e6d` | 2,48 |
| `vq360-ms05:l15ter-test` | `5458f1cab391` | 2,48 |
| `vq360-ms05:l16-test` | `ec85745286d9` | 2,48 |
| `vq360-ms06:dep3d` | `b978f3eba7c6` | 0,31 |
| `vq360-ms06:fb` | `6300e822af66` | 0,37 |
| `vq360-ms06:l15b-test` | `cd6582eb313a` | 0,31 |
| `vq360-ms07-l09-qualification:test` | `b2508410bd50` | 0,35 |
| `vq360-ms07-l10-qualification:test` | `1e5a95cd07d3` | 0,35 |
| `vq360-ms07-l11:runtime` | `b1432ae01357` | 0,29 |
| `vq360-ms07-l11:test` | `2563a0b59dee` | 0,35 |
| `vq360-ms07-l12:test` | `c85a72241148` | 0,35 |
| `vq360-ms07:l12bis` | `d7f014a21631` | 0,29 |
| `vq360-ms07:l12bis-test` | `ff65de4c1dcc` | 0,35 |
| `vq360-ms07:l16-test` | `d5186291fb41` | 0,35 |
| `vq360-portal-typecheck:dep3a` | `c7b04d42d815` | 0,44 |

Retour arrière : toutes sont reconstructibles depuis les fichiers suivis (ce sont des builds de qualification) ; aucune ne servait de retour arrière de la pile.

## 4. Inventaire des 51 conteneurs de qualification arrêtés (T6)

Aucun n'a été supprimé. Tous portent le préfixe `vq360`, sont arrêtés, ne partagent aucun volume nommé avec un conteneur actif et n'ont aucun volume anonyme. Supprimer un conteneur ne supprime pas ses volumes nommés, sauf avec `-v`, à proscrire ici.

| Projet Compose | Conteneurs | Images utilisées (exemple) | Dernier arrêt | Codes de sortie | Volumes nommés | Réseaux | Origine | Utilité | Risque de suppression |
|---|---:|---|---|---|---|---|---|---|---|
| `vq360-l15c-ms03` | 3 | `visionquality360-data-engineering:net11` | 2026-12-31 | 0 | — | `vq360-l15b-verify-auth`, `vq360-l15c-ms03_database`, `vq360-l15c-ms03_http`, `vq360-l15c-ms03_storage` | Pile principale, profil de publication | Tâches ponctuelles (`migrate`, `object-init`) et `publisher` optionnel de la pile principale, arrêtés par conception. | Élevé : définis par `l15c_stack.py`, ne pas retirer sans vérifier le profil. |
| `vq360-l15b-verify-ms07` | 1 | `vq360-ms07:net12` | 2026-12-31 | 0 | — | `vq360-l15b-verify-ms07_database` | Pile principale | Tâche `migrate` de MS07 terminée (code 0). | Élevé : fait partie de la définition de la pile principale. |
| `vq360-net4-ms03` | 1 | `visionquality360-data-engineering:net11` | 2026-12-30 | 0 | — | `vq360-net4-auth`, `vq360-net4-ms03_database`, `vq360-net4-ms03_http`, `vq360-net4-ms03_storage` | Qualification NET.4 | Pile isolée NET.4 terminée. | Faible, après archivage des preuves. |
| `vq360-frontend` | 2 | `vq360-frontend:l15` | 2026-12-21 | 0 | `vq360-frontend_studio`, `vq360-ms04-l11-qa_governance` | `vq360-l11-auth`, `vq360-ms04-tracking_default` | Qualification L15 | Portail et workbench de L15 arrêtés. | Faible. |
| `vq360-ms06-l14-qa` | 1 | `vq360-ms06:l15b` | 2026-12-21 | 0 | `vq360-ms06-l14-qa_history` | `vq360-l11-auth`, `vq360-ms06-l14-qa_model` | Qualification de phase (l14) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms07-l11-qa` | 4 | `vq360-ms07:l15b` | 2026-12-21 | 0, 143 | `vq360-ms07-l11-qa_database_data` | `vq360-l11-auth`, `vq360-ms07-l11-qa_database`, `vq360-ms07-l11-qa_http` | Qualification de phase (l11) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms02-l11-qa` | 1 | `vq360-ms02:l15` | 2026-12-21 | 143 | — | `vq360-l11-auth`, `vq360-ms02-l11-qa_http` | Qualification de phase (l11) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms04-l11-qa` | 1 | `vq360-ms04:l15` | 2026-12-21 | 0 | `vq360-ms04-l11-qa_governance` | `vq360-l11-auth`, `vq360-ms04-l11-qa_http`, `vq360-ms04-tracking_default` | Qualification de phase (l11) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms05-l12-qa` | 3 | `vq360-ms05:l12bis` | 2026-12-21 | 0, 137 | `vq360-ms05-l12-qa_prefect`, `vq360-ms05-l12-qa_quality` | `vq360-l11-auth`, `vq360-ms05-l12-qa_orchestration` | Qualification de phase (l12) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms01-l11-qa` | 3 | `vq360-ms01:l12bis` | 2026-12-21 | 0 | `vq360-ms01-l11-qa_inspections` | `vq360-l11-auth`, `vq360-ms01-l11-qa_edge` | Qualification de phase (l11) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms02-l10-qa` | 1 | `vq360-ms02-computer-vision:l09` | 2026-12-16 | 255 | — | `vq360-ms02-l10-qa_http`, `vq360-ms04-l10-auth` | Qualification de phase (l10) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms04-l10-qa` | 1 | `vq360-ms04-registry:l10` | 2026-12-16 | 255 | `vq360-ms04-l10-qa_governance` | `vq360-ms04-l10-auth`, `vq360-ms04-l10-qa_http`, `vq360-ms04-tracking_default` | Qualification de phase (l10) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms07-l10-qa` | 4 | `vq360-ms07-l10-qualification:runtime` | 2026-12-21 | 0, 143 | `vq360-ms07-l10-qa_database_data` | `vq360-ms04-l10-auth`, `vq360-ms07-l10-qa_database`, `vq360-ms07-l10-qa_http` | Qualification de phase (l10) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms04-tracking` | 1 | `vq360-ms04-tracking:l07` | 2026-12-21 | 255 | `vq360-ms04-tracking_artifacts`, `vq360-ms04-tracking_tracking` | `vq360-ms04-tracking_default` | Qualification L07 | MLflow de L07, volumes `artifacts` et `tracking`. | Moyen : volumes à conserver. |
| `vq360-ms02-l09-negative` | 1 | `vq360-ms02-computer-vision:l09` | 2026-12-14 | 143 | — | `vq360-ms02-l09-auth`, `vq360-ms02-l09-negative_http` | Qualification de phase (l09) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms02` | 1 | `vq360-ms02-computer-vision:l09` | 2026-12-16 | 255 | — | `vq360-ms02-l09-auth`, `vq360-ms02_http` | Qualification L09 | API MS02 de L09, sortie en erreur 255 lors d'un arrêt de machine. | Faible. |
| `vq360-ms07-l09-qa` | 3 | `vq360-ms07-l09-qualification:runtime` | 2026-12-21 | 0, 143 | `vq360-ms07-l09-qa_database_data` | `vq360-ms02-l09-auth`, `vq360-ms07-l09-qa_database`, `vq360-ms07-l09-qa_http` | Qualification de phase (l09) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms03-l051-qa` | 5 | `visionquality360-data-engineering:l06` | 2026-12-14 | 0 | `vq360-ms03-l051-qa_catalogue`, `vq360-ms03-l051-qa_objects`, `vq360-ms03-l06-source-qa` | `vq360-auth-l051-qa`, `vq360-ms03-l051-qa_database`, `vq360-ms03-l051-qa_http`, `vq360-ms03-l051-qa_storage` | Qualification de phase (l051) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms07-l051-qa` | 5 | `visionquality360-authentication:l051` | 2026-12-14 | 0, 143 | `vq360-ms07-l051-qa_database_data` | `vq360-auth-l051-qa`, `vq360-ms07-l051-qa_database`, `vq360-ms07-l051-qa_http` | Qualification de phase (l051) | Pile isolée de qualification terminée (preuves dans `evidence/` et rapports). | Faible pour le conteneur ; ses volumes portent des données de qualification à conserver. |
| `vq360-ms03-data` | 5 | `visionquality360-data-engineering:l05` | 2026-12-29 | 0, 137 | `vq360-ms03-data_catalogue`, `vq360-ms03-data_objects` | `vq360-auth-services`, `vq360-ms03-data_database`, `vq360-ms03-data_http`, `vq360-ms03-data_storage` | Ancienne pile MS03 (L05) | API, PostgreSQL, MinIO arrêtés ; volumes catalogue et objets. | Moyen : les volumes restent, le conteneur seul n'a pas de données. |
| `vq360-ms07` | 3 | `visionquality360-authentication:dev` | 2026-12-29 | 0, 143 | `vq360-ms07_database_data` | `vq360-auth-services`, `vq360-ms07_database`, `vq360-ms07_http` | Ancienne pile MS07 (phase de développement) | API, migration et PostgreSQL arrêtés ; volume `vq360-ms07_database_data`. | Moyen : base d'une ancienne pile, volume à conserver. |
| `vq360-ms03` | 1 | `visionquality360-data-engineering:dev` | 2026-12-29 | 0 | — | `vq360-auth-services`, `vq360-ms03-net` | Ancien MS03 de développement | Un conteneur arrêté. | Faible. |

Lecture :
- **Risque faible :** conteneurs de qualification de phase sans donnée propre. Seule la couche inscriptible et les journaux disparaissent.
- **Risque moyen :** les volumes nommés (bases MS07, catalogue et objets MS03, suivi MLflow) contiennent des données de qualification. Ils doivent rester ; seul le conteneur serait retiré.
- **Risque élevé :** `vq360-l15c-ms03` et `vq360-l15b-verify-ms07` sont déclarés par la pile principale (`l15c_stack.py`), ne pas les retirer sans examiner le profil.
- Retirer ces conteneurs libérerait les 15 étiquettes du niveau 3 du plan, qui n'étaient bloquées que par eux. Le volume de cette libération n'est pas encore chiffré.

## 5. Restes

- Niveau 2 du plan (31 images) et image sans étiquette `afaa499eb644` : non traités, en attente de décision.
- Cache de build et volumes : non traités.
- 150 scores : à rejouer.
