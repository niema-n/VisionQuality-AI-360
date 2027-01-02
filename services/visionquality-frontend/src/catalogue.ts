// L16.F.B: catalogue sections follow the real registry fields (origin, code prefix of qualification products, mode). No qualification is invented.
import type { Model, Product } from './domain';

export type ProductGroups = { industrial: Product[]; custom: Product[]; qualification: Product[] };
export const isQualificationProduct = (product: Pick<Product, 'code'>) => product.code.startsWith('qa_');

export function groupProducts(products: Product[]): ProductGroups {
  const groups: ProductGroups = { industrial: [], custom: [], qualification: [] };
  for (const product of products) {
    if (isQualificationProduct(product)) groups.qualification.push(product);
    else if (product.origin === 'mvtec_ad') groups.industrial.push(product);
    else groups.custom.push(product);
  }
  return groups;
}
export const modeLabel = (mode: string) => mode === 'diagnostic' ? 'Diagnostic · NO-GO' : 'Expérimental';

// CORR.2: French names and badges, and the capabilities each product really has. Nothing is invented: the recognition flag, the model statuses and
// the mode all come from the registry; the restrictions restate the scientific status already recorded (Screw NO-GO, nothing qualified).
const FRENCH_NAMES: Record<string, string> = { bottle: 'Bouteille', metal_nut: 'Écrou métallique', screw: 'Vis', toothbrush: 'Brosse à dents', ceramic_cap: 'Capsule en céramique' };
export const productLabel = (product: Pick<Product, 'code' | 'name'>) =>
  isQualificationProduct(product) ? `Fixture QA · ${product.code.slice(3)}` : FRENCH_NAMES[product.code] ?? product.name;
export const originLabel = (product: Pick<Product, 'code' | 'origin'>) =>
  isQualificationProduct(product) ? 'Qualification (fixture QA)' : product.origin === 'mvtec_ad' ? 'MVTec AD' : 'Personnalisée';

export type ProductChoices = { business: Product[]; qualification: Product[] };
/** Selector groups: business products first, QA fixtures apart (never mixed with the products people inspect). */
export function productChoices(products: Product[]): ProductChoices {
  const groups = groupProducts(products);
  return { business: [...groups.industrial, ...groups.custom], qualification: groups.qualification };
}

export type Capabilities = { recognition: boolean; anomaly: string; models: Model[]; deployed?: Model; restrictions: string[] };
const MODEL_STATUS: Record<string, number> = { deployed: 3, approved: 2, evaluated: 1, registered: 0 };

export function capabilities(product: Product, models: Model[] | undefined): Capabilities {
  const own = (models ?? []).filter((model) => model.product === product.code).sort((a, b) => b.version - a.version);
  const deployed = own.find((model) => model.status === 'deployed');
  const recognition = Boolean(product.recognition);
  const best = own.reduce<Model | undefined>((top, model) => !top || (MODEL_STATUS[model.status] ?? 0) > (MODEL_STATUS[top.status] ?? 0) ? model : top, undefined);
  const anomaly = models === undefined ? 'Modèles non consultables avec votre rôle'
    : deployed ? `Modèle déployé : ${deployed.algorithm.replaceAll('_', ' ')} v${deployed.version}`
      : own.length ? `${own.length} version${own.length > 1 ? 's' : ''} enregistrée${own.length > 1 ? 's' : ''}, aucune déployée` + (best ? ` (${best.status})` : '')
        : product.mode === 'diagnostic' ? 'Modèle gelé hors registre (diagnostic)' : 'Aucun modèle enregistré';
  const restrictions: string[] = [];
  if (product.mode === 'diagnostic') restrictions.push('NO-GO scientifique : revue humaine obligatoire, aucune décision automatique.');
  else restrictions.push('Expérimental : un score sous le seuil n’est pas une conformité confirmée.');
  if (!recognition) restrictions.push('Reconnaissance automatique indisponible : choisir le produit.');
  if (isQualificationProduct(product)) restrictions.push('Fixture créée par les essais : hors exploitation.');
  if (own.some((model) => model.fixture)) restrictions.push('Modèle entraîné sur des données synthétiques de qualification.');
  return { recognition, anomaly, models: own, deployed, restrictions };
}
