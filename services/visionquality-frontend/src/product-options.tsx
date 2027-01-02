import { productChoices, productLabel } from './catalogue';
import type { Product } from './domain';

/** <option> groups for a product selector: business products, then the QA fixtures apart. */
export function ProductOptions({ products, blank }: { products: Product[]; blank?: string }) {
  const { business, qualification } = productChoices(products);
  return <>
    {blank !== undefined && <option value="">{blank}</option>}
    <optgroup label="Produits">{business.map((product) => <option key={product.code} value={product.code}>{productLabel(product)}</option>)}</optgroup>
    {!!qualification.length && <optgroup label="Fixtures QA (qualification)">{qualification.map((product) => <option key={product.code} value={product.code}>{productLabel(product)}</option>)}</optgroup>}
  </>;
}
