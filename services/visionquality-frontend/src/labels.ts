// L16.F.B: French wording for technical keys and values shown by the portal. Unknown keys are humanised, never hidden.
const KEYS: Record<string, string> = {
  schema_version: 'Version du schéma', dataset_name: 'Nom du jeu', product_category: 'Catégorie de produit', dataset_root_name: 'Dossier racine',
  tree: 'Arborescence', ground_truth: 'Vérité terrain', n_files_total: 'Fichiers (total)', n_images: 'Images', n_masks: 'Masques', files_by_kind: 'Fichiers par type',
  extensions: 'Extensions', total_size_bytes: 'Taille totale (octets)', image_file_size_bytes: 'Taille des images (octets)', mask_file_size_bytes: 'Taille des masques (octets)',
  image_dimensions: 'Dimensions des images', image_width: 'Largeur des images', image_height: 'Hauteur des images', image_channels: 'Canaux des images',
  image_pixel_modes: 'Modes de pixels des images', image_pixel_dtypes: 'Types de pixels des images', image_formats: 'Formats des images',
  mask_dimensions: 'Dimensions des masques', mask_pixel_modes: 'Modes de pixels des masques', mask_pixel_dtypes: 'Types de pixels des masques',
  license_files: 'Fichiers de licence', license_present: 'Licence présente', readme_present: 'Fichier README présent', relative_path: 'Chemin relatif', sha256: 'Empreinte SHA-256',
  count: 'Nombre', min: 'Minimum', max: 'Maximum', mean: 'Moyenne', total: 'Total', image: 'Image', mask: 'Masque', license: 'Licence', readme: 'README',
  observed_days: 'Jours observés', metric: 'Indicateur', experimental: 'Expérimental', status: 'État', source: 'Source', prediction: 'Prévision',
  validation_count: 'Points de validation', mae: 'Erreur absolue moyenne', persistence_mae: 'Erreur absolue de la persistance', validation_from: 'Validation du',
  validation_through: 'Validation jusqu’au', model_version: 'Version du modèle', product: 'Produit', release: 'Version', configuration: 'Configuration',
  metrics: 'Métriques', mlflow: 'Suivi MLflow', phase_en_echec: 'Phase en échec',
  training_through: 'Entraînement jusqu’au', horizon: 'Horizon', method: 'Méthode', strategy: 'Stratégie', n_folds: 'Nombre de plis', folds: 'Plis',
};
const VALUES: Record<string, string> = {
  insufficient_data: 'Données insuffisantes', reviewed_defect_rate: 'Taux de défauts révisés', simulation: 'Simulation', operational: 'Opérationnel',
  qualification: 'Qualification', failed: 'Échec', succeeded: 'Réussi', queued: 'En file', training: 'En entraînement',
  rolling_origin: 'Origine glissante', next_observed_day: 'Prochain jour observé',
  evaluated: 'Évalué', deployed: 'Déployé', registered: 'Enregistré', approved: 'Approuvé', deployment: 'Déploiement', rollback: 'Retour arrière',
};
const ROLES: Record<string, string> = {
  admin: 'Administrateur', operator: 'Opérateur', quality_manager: 'Responsable qualité', ml_engineer: 'Ingénieur ML', data_engineer: 'Ingénieur données', viewer: 'Lecteur',
};
const humanise = (name: string) => { const text = name.replaceAll('_', ' '); return text.charAt(0).toUpperCase() + text.slice(1); };

export const keyLabel = (name: string) => KEYS[name] ?? humanise(name);
export const valueLabel = (value: string) => VALUES[value] ?? value;
export const roleLabel = (role: string) => ROLES[role] ?? humanise(role);
/** Data Studio entry: the dataset name alone is ambiguous (three MVTec categories share one name). */
export const datasetTitle = (dataset: { dataset_name: string; product_category: string }) =>
  dataset.product_category && dataset.product_category !== dataset.dataset_name ? `${dataset.dataset_name} · ${dataset.product_category}` : dataset.dataset_name;
/** French decimals for numbers rendered as text by toFixed. */
export const frDecimal = (text: string) => text.replaceAll('.', ',');
