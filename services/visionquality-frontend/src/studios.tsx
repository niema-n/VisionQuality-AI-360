import { Database, GitBranch, Play, Plus, RotateCcw, Upload } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, json, message } from './api';
import { mebibytes } from './config';
import { groupProducts, modeLabel } from './catalogue';
import { CLASS_LABELS } from './detection';
import { cleanName, dateTime, type Deploy, type Model, type Product } from './domain';
import { datasetTitle, valueLabel } from './labels';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Panel, Status, Table } from './ui';

function ProductCard({ product }: { product: Product }) {
  return <article className="panel product-card">
    <div className="flex items-start justify-between gap-3"><span className="metric-icon"><Database size={21} /></span>
      <Badge tone={product.mode === 'diagnostic' ? 'amber' : 'green'}>{modeLabel(product.mode)}</Badge></div>
    <h2>{product.name}</h2><code>{product.code}</code>
    <div className="product-meta"><span>Origine</span><strong>{product.origin === 'mvtec_ad' ? 'MVTec AD' : 'Personnalisée'}</strong></div>
    <div className="product-meta"><span>Reconnaissance</span><strong>{product.recognition ? 'Prototype disponible' : 'Indisponible'}</strong></div>
  </article>;
}

// `created` keeps the collapsed qualification list open when the product that was just registered belongs to it.
function ProductSections({ products, created }: { products: Product[]; created?: string }) {
  const groups = groupProducts(products);
  return <>
    <p className="inline-note" data-testid="catalogue-status-note">Aucun produit n’est qualifié : chaque carte indique le mode réel défini par le registre (expérimental, ou diagnostic NO-GO).</p>
    {!!groups.industrial.length && <section aria-label="Produits MVTec AD"><h3>Produits MVTec AD ({groups.industrial.length})</h3><div className="cards-grid">{groups.industrial.map((product) => <ProductCard key={product.code} product={product} />)}</div></section>}
    {!!groups.custom.length && <section aria-label="Produits personnalisés"><h3>Produits personnalisés ({groups.custom.length})</h3><div className="cards-grid">{groups.custom.map((product) => <ProductCard key={product.code} product={product} />)}</div></section>}
    <p className="inline-note" data-testid="detector-note">Le détecteur expérimental de l’inspection en direct reconnaît quatre classes ({Object.values(CLASS_LABELS).join(', ')}) : ce sont des classes du détecteur, pas des produits du registre.</p>
    {!!groups.qualification.length && <details data-testid="qualification-products" open={groups.qualification.some((product) => product.code === created) || undefined}><summary>Produits de qualification ({groups.qualification.length}) · créés par les essais, sans valeur industrielle</summary>
      <div className="cards-grid">{groups.qualification.map((product) => <ProductCard key={product.code} product={product} />)}</div></details>}
  </>;
}

export function Catalogue() {
  const { client, can } = useWorkspace();
  const listing = useResource('products', (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const [adding, setAdding] = useState(false);
  const [created, setCreated] = useState<string>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError('');
    const values = new FormData(event.currentTarget);
    try {
      await client.get('ms04', '/v1/products', json({ code: values.get('code'), name: values.get('name'), origin: values.get('origin') }));
      setCreated(String(values.get('code'))); listing.reload(); setAdding(false);
    } catch (reason) { setError(message(reason)); }
    finally { setBusy(false); }
  }
  return <>
    <Heading title="Catalogue produits" subtitle="Produits enregistrés et mode d’exploitation défini par le registre." actions={can('models:deploy') &&
      <button className="button primary" onClick={() => setAdding(!adding)}><Plus size={17} />Ajouter un produit</button>} />
    {adding && <Panel title="Nouveau produit"><form className="form-grid" onSubmit={add}>
      <label>Code<input name="code" pattern="[a-z0-9][a-z0-9_\-]{0,39}" required maxLength={40} placeholder="bague_aluminium" /></label>
      <label>Nom<input name="name" required maxLength={100} placeholder="Bague aluminium" /></label>
      <label>Origine<select name="origin"><option value="custom">Personnalisée</option><option value="mvtec_ad">MVTec AD</option></select></label>
      <button className="button primary" disabled={busy}>{busy ? 'Enregistrement…' : 'Enregistrer'}</button>
      <Status error={error} />
    </form></Panel>}
    <Status loading={listing.loading} error={listing.error} empty={listing.value?.length === 0 ? 'Aucun produit enregistré.' : undefined} />
    {listing.value && <ProductSections products={listing.value} created={created} />}
  </>;
}

type Dataset = { dataset_id: string; dataset_name: string; product_category: string; description: string; license: string;
  reports: Record<string, boolean> };
type Version = { version: string; parent_version: string | null };
type Release = { version: string; product: string; origin: string; license: string; splits: Record<string, number>;
  dvc: string; validation: string };
type Limits = { archive_bytes: number; max_files: number; image_bytes: number; max_dimension: number; max_pixels: number };
type Job = { id: string; product: string; release: string; configuration: Record<string, number>; status: string;
  metrics?: unknown; model_sha256?: string; registration?: string; failed_phase?: string };

function Intake() {
  const { client, can } = useWorkspace();
  const releases = useResource('my-releases', (signal) => client.studio<Release[]>('ms03', 'releases', { signal }));
  const limits = useResource('release-limits', (signal) => client.studio<Limits>('ms03', 'limits', { signal }));
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const [last, setLast] = useState<Release>();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const archive = data.get('archive');
    if (!(archive instanceof File) || !archive.size) return;
    if (limits.value && archive.size > limits.value.archive_bytes) { setError(`L’archive dépasse ${mebibytes(limits.value.archive_bytes)}.`); return; }
    setWorking(true); setError(''); setLast(undefined);
    try {
      setLast(await client.studio<Release>('ms03', 'releases', { method: 'POST', body: archive,
        headers: { 'Content-Type': 'application/zip' } }, new URLSearchParams({ product: String(data.get('product')),
        license_id: String(data.get('license')), origin: String(data.get('origin')) })));
      form.reset(); releases.reload();
    } catch (failure) { setError(message(failure)); }
    finally { setWorking(false); }
  }
  return <Panel title="Importation et versionnement" aside={<Badge>Pandera · DVC</Badge>}>
    {can('datasets:write') && <form className="form-grid" onSubmit={submit}>
      <label>Produit de l’archive<input name="product" pattern="[a-z0-9][a-z0-9_\-]{0,39}" required /></label>
      <label>Licence<input name="license" minLength={2} maxLength={120} required /></label>
      <label>Provenance<select name="origin" aria-label="Provenance"><option value="custom">Jeu personnalisé</option><option value="synthetic">Qualification synthétique</option></select></label>
      <label>Archive ZIP<input name="archive" type="file" accept=".zip,application/zip" required /></label>
      <button className="button primary" disabled={working}><Upload size={16} />{working ? 'Validation Pandera et DVC…' : 'Importer et valider'}</button>
    </form>}
    <p className="inline-note">{limits.value ? `Archive ZIP jusqu’à ${mebibytes(limits.value.archive_bytes)}, ${limits.value.max_files} images de ${mebibytes(limits.value.image_bytes)} au plus, ${limits.value.max_dimension} px par côté. ` : 'Archive ZIP. '}
      Images PNG ou JPEG (les JPEG sont convertis en PNG sans perte supplémentaire). Dossiers train/normal, validation/normal et evaluation/normal ou evaluation/&lt;défaut&gt;.</p>
    <Status error={error || releases.error} loading={releases.loading} />
    {last && <p className="notice" role="status"><Badge tone="green">Pandera validé</Badge>Version DVC <code>{last.version.slice(0, 16)}</code></p>}
    {!!releases.value?.length && <Table columns={['Produit', 'Source', 'Splits', 'Version', 'DVC']} rows={releases.value.map((value) => ({
      id: value.version, cells: [value.product, value.origin === 'synthetic' ? <Badge tone="amber">Synthétique</Badge> : value.origin,
        Object.entries(value.splits).map(([key, count]) => `${key} ${count}`).join(' · '), <code title={value.version}>{value.version.slice(0, 16)}</code>, <code>{value.dvc}</code>],
    }))} />}
  </Panel>;
}

function TrainingWorkbench({ refreshRegistry }: { refreshRegistry: () => void }) {
  const { client, can } = useWorkspace();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const releases = useResource(can('datasets:read') ? 'training-releases' : null,
    (signal) => client.studio<Release[]>('ms03', 'releases', { signal }));
  const jobs = useResource('training-jobs', (signal) => client.studio<Job[]>('ms04', 'trainings', { signal }));
  const running = !!jobs.value?.some((job) => ['queued', 'training', 'registration'].includes(job.status));
  const completed = jobs.value?.filter((job) => job.status === 'succeeded').length ?? 0;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(jobs.reload, 1800);
    return () => window.clearInterval(timer);
  }, [running]);
  useEffect(() => { if (completed) refreshRegistry(); }, [completed]);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = new FormData(event.currentTarget);
    setLoading(true); setError('');
    try {
      await client.studio<Job>('ms04', 'trainings', json({ release: value.get('release'), size: Number(value.get('size')),
        seed: Number(value.get('seed')), batch_size: Number(value.get('batch')),
        coreset_sampling_ratio: Number(value.get('ratio')) }));
      jobs.reload();
    } catch (failure) { setError(message(failure)); }
    finally { setLoading(false); }
  }
  return <Panel title="Entraînement configurable" aside={<Badge>PatchCore · CPU</Badge>}>
    <form className="form-grid" onSubmit={submit}>
      <label>Version validée<select name="release" aria-label="Version validée" required><option value="">Sélectionner</option>{releases.value?.map((release) =>
        <option key={release.version} value={release.version}>{release.product} · {release.version.slice(0, 10)} · {release.origin}</option>)}</select></label>
      <label>Taille<select name="size"><option>128</option><option>256</option></select></label>
      <label>Seed<input name="seed" type="number" min={0} max={4294967295} defaultValue={42} required /></label>
      <label>Batch<input name="batch" type="number" min={1} max={16} defaultValue={4} required /></label>
      <label>Coreset<input name="ratio" type="number" min={0.005} max={0.1} step={0.001} defaultValue={0.01} required /></label>
      <button className="button primary" disabled={loading || running || !releases.value?.length}><Play size={16} />{running ? 'Travail en cours…' : 'Démarrer l’entraînement'}</button>
    </form>
    <Status loading={jobs.loading && !jobs.value} error={error || jobs.error || releases.error} />
    <p className="inline-note">Le registre conserve le modèle et ses métriques. Le déploiement expérimental passe par une approbation distincte.</p>
    {jobs.value?.map((job) => <details key={job.id}><summary>{job.product} · {job.status === 'succeeded' ? 'Enregistré dans MLflow' : job.status}</summary>
      <DataTree data={{ version: job.release, configuration: job.configuration, ...(job.registration ? { mlflow: job.registration } : {}),
        ...(job.metrics ? { metrics: job.metrics } : {}), ...(job.failed_phase ? { phase_en_echec: job.failed_phase } : {}) }} /></details>)}
  </Panel>;
}

export function DataStudio() {
  const { client, can } = useWorkspace();
  const datasets = useResource('datasets', (signal) => client.get<{ datasets: Dataset[] }>('ms03', '/api/v1/datasets', { signal }));
  const [id, select] = useState('');
  const current = id || datasets.value?.datasets[0]?.dataset_id || '';
  const [report, tab] = useState<'profile' | 'quality'>('profile');
  const [publication, setPublication] = useState<unknown>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [version, setVersion] = useState('');
  const datasetPath = `/api/v1/catalogue/${encodeURIComponent(current)}/versions`;
  const detail = useResource(current ? `${current}:${report}` : null, (signal) =>
    client.get<unknown>('ms03', `/api/v1/datasets/${encodeURIComponent(current)}/${report}`, { signal }));
  // Three distinct states: 404 = this dataset was never published, 200 with no row = empty catalogue, anything else = catalogue unavailable.
  // The catalogue index is read first so that a never-published dataset does not trigger an expected 404; a 404 on the versions call
  // (race with a deletion) is still handled, and every other failure stays visible as "unavailable".
  const versions = useResource(current ? `${current}:versions` : null, async (signal) => {
    const index = await client.get<{ id: string }[]>('ms03', '/api/v1/catalogue?limit=100', { signal });
    if (!index.some((entry) => entry.id === current)) return { unpublished: true, rows: [] as Version[] };
    try { return { unpublished: false, rows: await client.get<Version[]>('ms03', datasetPath, { signal }) }; }
    catch (reason) { if (reason instanceof ApiError && reason.status === 404) return { unpublished: true, rows: [] as Version[] }; throw reason; }
  });
  async function publish(event: FormEvent) {
    event.preventDefault(); setPending(true); setError(''); setPublication(undefined);
    try {
      setPublication(await client.get('ms03', `${datasetPath}/${encodeURIComponent(version)}/publications`, { method: 'POST' }));
      versions.reload();
    } catch (reason) { setError(message(reason)); }
    finally { setPending(false); }
  }
  return <>
    <Heading title="Data Studio" subtitle="Profil, validation et versions des jeux de données référencés par MS03." />
    <Status loading={datasets.loading} error={datasets.error} />
    <div className="detail-grid"><Panel title="Jeux de données">
      <nav className="entity-list" aria-label="Jeux de données">{datasets.value?.datasets.map((dataset) =>
        <button className={dataset.dataset_id === current ? 'selected' : ''} key={dataset.dataset_id} onClick={() => { select(dataset.dataset_id); setPublication(undefined); setError(''); }}>
          <Database size={17} /><span>{datasetTitle(dataset)}<small>{dataset.license}</small></span></button>)}</nav>
    </Panel><div className="stack">
      <Panel title="Rapports MS03" aside={<div className="segmented"><button className={report === 'profile' ? 'selected' : ''} onClick={() => tab('profile')}>Profil</button>
        <button className={report === 'quality' ? 'selected' : ''} onClick={() => tab('quality')}>Qualité</button></div>}>
        <Status loading={detail.loading} error={detail.error} />{detail.value != null && <DataTree data={detail.value} />}
      </Panel>
      <Panel title="Versions publiées" aside={<GitBranch size={17} />}><Status loading={versions.loading} error={versions.error ? `Catalogue indisponible : ${versions.error}` : undefined}
        empty={versions.value?.unpublished ? 'Ce jeu n’a jamais été publié dans le catalogue (aucune version).' : versions.value?.rows.length === 0 ? 'Catalogue vide : aucune version publiée pour ce jeu.' : undefined} />
        {!!versions.value?.rows.length && <Table columns={['Version', 'Parent']} rows={versions.value.rows.map((entry) => ({
          id: entry.version, cells: [<code>{entry.version}</code>, entry.parent_version ?? '—'],
        }))} />}
        {can('datasets:write') && current && <form className="inline-form" onSubmit={publish}>
          <label>Version Gold qualifiée<input value={version} onChange={(event) => setVersion(event.target.value)} required pattern="[a-f0-9]{64}" maxLength={64} placeholder="64 caractères hexadécimaux" aria-describedby="gold-help" /><small id="gold-help" className="muted">Empreinte de la version Gold validée par Pandera et DVC (voir « Importation et versionnement »).</small></label>
          <button className="button primary" disabled={pending}>{pending ? 'Publication…' : 'Publier'}</button>
        </form>}
        <Status error={error} />{publication != null && <DataTree data={publication} />}
      </Panel>
    </div></div>
    <Intake />
  </>;
}

export function MLStudio() {
  const { client, can } = useWorkspace();
  const models = useResource('models', (signal) => client.get<Model[]>('ms04', '/v1/models', { signal }));
  const products = useResource('ml-products', (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const [product, filter] = useState('');
  const [selected, select] = useState<Model>();
  const [proposal, setProposal] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const key = product || products.value?.[0]?.code || '';
  const route = `/v1/deployments/experimental/${encodeURIComponent(key)}`;
  const deployments = useResource(key ? `deployment:${key}` : null, (signal) => client.get<Deploy[]>('ms04', route, { signal }));
  const newest = deployments.value?.reduce<Deploy | undefined>((latest, record) =>
    !latest || record.generation > latest.generation ? record : latest, undefined);
  const available = models.value?.filter((model) => model.product === key) ?? [];
  async function action(operation: 'deploy' | 'rollback' | 'approve', target?: string | null) {
    if (!target) return;
    setPending(true); setError('');
    try {
      if (operation === 'approve') await client.get('ms04', `/v1/models/${encodeURIComponent(target)}/approvals`, json({ environment: 'experimental', reason }));
      else await client.get('ms04', route + (operation === 'rollback' ? '/rollbacks' : ''), json({
        model_id: target, reason, expected_generation: newest?.generation ?? 0,
      }));
      deployments.reload(); models.reload(); setReason('');
    } catch (failure) { setError(message(failure)); }
    finally { setPending(false); }
  }
  return <>
    <Heading title="ML Studio" subtitle="Versions du registre MLflow, métriques et déploiements expérimentaux." actions={
      <label className="inline-label">Produit<select value={key} onChange={(event) => { filter(event.target.value); select(undefined); setProposal(''); }}>
        {products.value?.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}
      </select></label>} />
    <Status loading={models.loading || products.loading} error={models.error || products.error} />
    <div className="detail-grid"><Panel title="Versions enregistrées"><div className="entity-list">{available.map((model) =>
      <button key={model.id} className={selected?.id === model.id ? 'selected' : ''} onClick={() => select(model)}><GitBranch size={17} /><span>{cleanName(model.algorithm)} · v{model.version}<small>{valueLabel(model.status)}</small></span></button>)}</div>
    </Panel><div className="stack">
      <Panel title="Qualification du modèle" aside={selected && <Badge tone="green">v{selected.version}</Badge>}>
        {selected ? <><h3>{selected.name}</h3><code className="break-anywhere">{selected.sha256}</code>
          <DataTree data={selected.evidence.metrics ?? selected.evidence.official_summary} />
          {selected.fixture && <Badge tone="amber">Données synthétiques de qualification</Badge>}</> :
          <Status empty="Sélectionnez une version pour consulter ses métriques." />}
      </Panel>
      <Panel title="Déploiement expérimental" aside={key === 'screw' && <Badge tone="amber">NO-GO scientifique</Badge>}>
        <Status loading={deployments.loading} error={deployments.error || error} />
        {newest && <p className="muted">Génération {newest.generation} · {dateTime(newest.at)} · {valueLabel(newest.kind)}</p>}
        {key !== 'screw' && (can('models:deploy') || can('models:publish')) && <div className="form-grid">
          <label>Version<select value={proposal} onChange={(event) => setProposal(event.target.value)}><option value="">Sélectionner</option>
            {available.map((entry) => <option value={entry.id} key={entry.id}>{entry.algorithm} v{entry.version} · {valueLabel(entry.status)}</option>)}</select></label>
          <label>Motif<input value={reason} maxLength={240} onChange={(event) => setReason(event.target.value)} /></label>
          <div className="toolbar">
            {can('models:publish') && !can('models:deploy') && <button className="button secondary" disabled={pending || !proposal || reason.trim().length < 3} onClick={() => void action('approve', proposal)}>Approuver</button>}
            {can('models:deploy') && <><button className="button primary" disabled={pending || !proposal || reason.trim().length < 3} onClick={() => void action('deploy', proposal)}>Déployer</button>
              <button className="button secondary" disabled={pending || !newest?.previous_id || reason.trim().length < 3} onClick={() => void action('rollback', newest?.previous_id)}><RotateCcw size={15} />Rollback</button></>}
          </div>
        </div>}
      </Panel>
    </div></div>
    {can('models:write') && <TrainingWorkbench refreshRegistry={models.reload} />}
  </>;
}
