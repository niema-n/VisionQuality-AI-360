# L16.1B - scenarios controles en pile isolee (net4, images :net11)

Mesures reelles du 2026-12-29. Les alertes synthetiques portent le label `qualification="synthetic"`.

| Scenario | Resultat |
|---|---|
| Inhibition Alertmanager | `VQTargetDown{service=ms99}` (critique) injecte avec `VQHighLatencyP95{service=ms99}` (avertissement) : le second passe a l'etat **suppressed** (inhibe par la regle `VQTargetDown`) ; le temoin `VQHighLatencyP95{service=ms98}` reste **active** |
| MLflow arrete (supervision minimale) | La sonde de MS04 (`vq360_model_tracking_up`) passe a 0 ; `VQModelTrackingDown` (critique, 3 min) se declenche environ 255 s apres l'arret et arrive sur le canal critique ; apres redemarrage de MLflow (environ 2 min de demarrage sous charge) la sonde repasse a 1 et la resolution est notifiee |
| Effets en cascade observes pendant l'arret de MLflow | MS02 devient non pret (`VQModelsNotReady`, `VQTargetDown` ms02 passagers) car il resout ses modeles via MS04/MLflow ; `VQHighErrorRatio` et `VQHighLatencyP95` de ms04 en attente ou declenchees : dependances reelles, pas des fausses alertes |
| MS07 autorite (HTTPS 8443) | Non joignable depuis le reseau de services de net4 ; supervision ajoutee par un job Prometheus optionnel (`observability/compose.authority.yaml`) qualifie sur la pile principale |
| Metriques video, derive, erreurs de vision, revues | **Non exercees de bout en bout** : la detection et le flux video exigent le detecteur dans net4. Couvertes par tests unitaires uniquement |
