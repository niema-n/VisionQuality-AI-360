// L16.F.B: catalogue sections follow the real registry fields (origin, code prefix of qualification products, mode). No qualification is invented.
import type { Product } from './domain';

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
