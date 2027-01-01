# Classement des 42 échecs et de l'erreur des tests de bibliothèque

Source : `test-ids-after.txt` (605 tests, 562 réussis, 42 échecs, 1 erreur). Identiques dans l'environnement historique et dans l'image épinglée : ce sont des limites de l'environnement de test hors ligne, pas des régressions. Causes relevées en relançant uniquement les 6 fichiers concernés (`--tb=line`), sans télécharger de poids.

| Fichier | Tests en échec | Cause relevée | Pertinence pour VisionQuality AI 360 | Décision |
|---|---|---|---|---|
| `tests/unit/engine/test_checkpoint_io.py` | 10 | `huggingface_hub LocalEntryNotFoundError` : le test charge un backbone pré-entraîné depuis le Hub, conteneur sans réseau | Aucune : MS02 charge ses propres poids (`load_state_dict(strict=True)`), jamais le Hub (`pre_trained=False`) | Non corrigé, documenté |
| `tests/unit/models/test_feature_extractor.py` | 9 | 8 × Hub hors ligne, 1 × résolution DNS impossible (téléchargement timm/torchvision) | Aucune : le backbone ResNet-18 est un fichier épinglé par SHA-256 (`f37072fd…`) | Non corrigé, documenté |
| `tests/unit/models/test_model_utils.py` | 7 | Hub hors ligne (`get_model` instancie des modèles pré-entraînés) | Aucune | Non corrigé, documenté |
| `tests/unit/models/components/base/test_anomaly_module.py` | 12 (`test_from_config[…]`) | `jsonargparse` : `ValueError … Expected NoneType. Got Namespace(class_path=…)` à l'analyse des configurations d'exemple amont (`pre_trained: true`) | Aucune : `from_config` est l'API CLI d'Anomalib, non utilisée | Non corrigé, documenté |
| `tests/unit/engine/test_engine.py` | 1 | même erreur `jsonargparse` | Aucune (moteur CLI) | Non corrigé, documenté |
| `tests/unit/models/components/base/test_buffer_list_mixin.py` | 1 | `Torch not compiled with CUDA enabled` : le test demande un GPU | Aucune : le projet est CPU uniquement | Non corrigé, documenté |
| `tests/unit/data/utils/test_path.py` | 2 | `DID NOT RAISE PermissionError` : le conteneur s'exécute en root, qui contourne les droits de fichier | Aucune | Non corrigé, documenté |
| `tests/unit/data/utils/test_image.py` | 1 erreur de collecte | `ModuleNotFoundError: pytest_mock` (plugin absent de l'image, comme dans l'ancienne) | Aucune | Non corrigé, documenté |

Aucun de ces tests n'exerce un chemin utilisé par l'application. Ils ne sont **ni exclus ni masqués** : la suite complète reste exécutable avec `docker/ms02-base/run_library_tests.sh` et ses 605 identifiants sont versionnés. Corriger leur environnement exigerait de télécharger les poids du Hub ou d'installer `pytest-mock` : inutile pour une suite qui ne teste plus notre code, donc non fait (consigne : ne pas télécharger inutilement).

## Tests qui comptent pour l'application (ciblés, relancés dans cette phase)

| Suite | Résultat | Où |
|---|---|---|
| MS02 : `test_vision`, `test_registry_models`, `test_worker`, `test_gold` | 29 réussis (image MS02 reconstruite) | `evidence/refactor-phase-b/ms02-tests-new-image.txt` (non versionné) |
| MS04 : `test_tracking.py` (MLflow réel) | 5 réussis dans `vq360-ms04-tracking:net4` | cette phase |
| MS04 : gouvernance et catalogue | 4 réussis | phase précédente |
| MS01 | 6 réussis | phase précédente |
| Qualification HTTP authentifiée de MS02 (150 images) | exacte, écart de score 0.0 | `docs/refactoring/net4-qualification.md` |
