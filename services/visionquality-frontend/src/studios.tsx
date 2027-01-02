import { Database, GitBranch, Play, Plus, RotateCcw, Upload } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, json, message } from './api';
import { mebibytes } from './config';
import { capabilities, groupProducts, productChoices, isQualificationProduct, modeLabel, originLabel, productLabel } from './catalogue';
import { ProductOptions } from './product-options';
import { CLASS_LABELS } from './detection';
import { dateTime, type Deploy, type Model, type Product } from './domain';
import { datasetTitle, valueLabel } from './labels';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Panel, Status, Table } from './ui';
import { algoLabel, bytesLabel, limitationFr, candidateSummary, checksOf, cohortsOf, COHORT_HELP, COHORT_LABEL, criteriaOf, datasetKind, importProblem, lineageOf, modelsOfDataset,
  QUALIFICATION_FR, splitsOf, stageIndex, STAGES, type BarRow, type Cohort } from './lot-b';
import { CountBars, Checklist, Confusion, MetricBars, Stacked, Stepper, Timeline, frNumber as fixedFr } from './viz';

function ProductCard({ product, models }: { product: Product; models: Model[] | undefined }) {
  const ability = capabilities(product, models);
  const diagnostic = product.mode === 'diagnostic';
  return <article className="panel product-card" data-testid="product-card" data-product={product.code}>
    <div className="flex items-start justify-between gap-3"><span className="metric-icon"><Database size={21} /></span>
      <span className="flex flex-wrap gap-2"><Badge tone={diagnostic ? 'amber' : 'green'}>{modeLabel(product.mode)}</Badge>
        {isQualificationProduct(product) && <Badge>Fixture QA</Badge>}</span></div>
    <h2>{productLabel(product)}</h2><code>{product.code}</code>
    <div className="product-meta"><span>Origine</span><strong>{originLabel(product)}</strong></div>
    <div className="product-meta"><span>Reconnaissance</span><strong>{ability.recognition ? 'Signature disponible' : 'Indisponible'}</strong></div>
    <div className="product-meta"><span>Détection d’anomalies</span><strong>{ability.anomaly}</strong></div>
    <ul className="restrictions" aria-label={`Restrictions de ${productLabel(product)}`}>{ability.restrictions.map((line) => <li key={line}>{line}</li>)}</ul>
  </article>;
}

// `created` keeps the collapsed qualification list open when the product that was just registered belongs to it.
function ProductSections({ products, models, created }: { products: Product[]; models: Model[] | undefined; created?: string }) {
  const groups = groupProducts(products);
  const card = (product: Product) => <ProductCard key={product.code} product={product} models={models} />;
  return <>
    <p className="inline-note" data-testid="catalogue-status-note">Aucun produit n’est qualifié : chaque carte indique le mode réel défini par le registre (expérimental, ou diagnostic NO-GO), les capacités disponibles et leurs restrictions.</p>
    {!!groups.industrial.length && <section aria-label="Produits MVTec AD"><h3>Produits MVTec AD ({groups.industrial.length})</h3><div className="cards-grid">{groups.industrial.map(card)}</div></section>}
    {!!groups.custom.length && <section aria-label="Produits personnalisés"><h3>Produits personnalisés ({groups.custom.length})</h3><div className="cards-grid">{groups.custom.map(card)}</div></section>}
    <p className="inline-note" data-testid="detector-note">Le détecteur expérimental de l’inspection en direct reconnaît quatre classes ({Object.values(CLASS_LABELS).join(', ')}) : ce sont des classes du détecteur, pas des produits du registre.</p>
    {!!groups.qualification.length && <details data-testid="qualification-products" open={groups.qualification.some((product) => product.code === created) || undefined}><summary>Fixtures de qualification QA ({groups.qualification.length}) · créées par les essais automatiques, hors exploitation</summary>
      <div className="cards-grid">{groups.qualification.map(card)}</div></details>}
  </>;
}

export function Catalogue() {
  const { client, can } = useWorkspace();
  const listing = useResource('products', (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const registry = useResource(can('models:read') ? 'catalogue-models' : null, (signal) => client.get<Model[]>('ms04', '/v1/models', { signal }));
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
    {listing.value && (!can('models:read') || registry.value || registry.error) && <ProductSections products={listing.value} models={can('models:read') ? registry.value : undefined} created={created} />}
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
    const problem = importProblem({ product: String(data.get('product') ?? ''), license: String(data.get('license') ?? ''), file: archive instanceof File ? archive : null });
    if (problem) { setError(problem); return; }
    if (!(archive instanceof File)) return;
    if (limits.value && archive.size > limits.value.archive_bytes) { setError(`L’archive dépasse ${mebibytes(limits.value.archive_bytes)} : réduisez-la ou retirez des images.`); return; }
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
      <label>Produit de l’archive<input name="product" pattern="[a-z0-9][a-z0-9_\-]{0,39}" required placeholder="exemple : disque_test" title="Minuscules, chiffres, « _ » ou « - », 40 caractères au plus" /></label>
      <label>Licence<input name="license" minLength={2} maxLength={120} required placeholder="exemple : CC0-1.0" /></label>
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

const DEMO_USE_FR: Record<string, string> = { confirmed_used: 'Utilisées par l’entraînement de démonstration', confirmed_not_used: 'Confirmées non utilisées', unknown: 'Usage inconnu' };
const DEMO_USE_TONE: Record<string, string> = { confirmed_used: 'seg-amber', confirmed_not_used: 'seg-mint', unknown: 'seg-grey' };
const numberOf = (value: unknown) => typeof value === 'number' ? value : 0;
const recordOf = (value: unknown): Record<string, unknown> => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};

function ProfileView({ profile }: { profile: unknown }) {
  const data = recordOf(profile);
  const tree = recordOf(data.tree) as Record<string, number>;
  const { splits, masks } = splitsOf(tree);
  const sizes = recordOf(data.image_dimensions); const formats = recordOf(data.image_formats);
  const licenses = Array.isArray(data.license_files) ? data.license_files.length : 0;
  const defects = splits.filter((split) => split.id !== 'train').flatMap((split) => split.parts.filter((part) => !['good', 'normal'].includes(part.name)).map((part) => ({ id: `${split.id}/${part.name}`, label: part.label, count: part.count, tone: 'seg-rose' })));
  return <div data-testid="profile-view">
    <div className="mini-metrics"><div><span>Images</span><strong>{numberOf(data.n_images)}</strong></div><div><span>Masques</span><strong>{numberOf(data.n_masks) || masks}</strong></div>
      <div><span>Taille totale</span><strong>{bytesLabel(numberOf(data.total_size_bytes))}</strong></div>
      <div><span>Dimensions</span><strong>{Object.keys(sizes).join(', ') || '—'}</strong></div><div><span>Format</span><strong>{Object.keys(formats).join(', ') || '—'}</strong></div>
      <div><span>Licence</span><strong>{data.license_present === true ? `${licenses} fichier${licenses > 1 ? 's' : ''}` : 'Absente'}</strong></div></div>
    {splits.length > 0 ? <>
      <h3>Répartition entre entraînement, validation et test</h3>
      <Stacked label="Répartition des images par partition" parts={splits.map((split, index) => ({ id: split.id, label: split.label, count: split.total, tone: ['seg-mint', 'seg-amber', 'seg-rose', 'seg-grey'][index % 4] }))} />
      {splits.map((split) => <details key={split.id} className="explain"><summary>{split.label} : {split.total} images</summary>
        <CountBars label={`Catégories de la partition ${split.label}`} rows={split.parts.map((part) => ({ id: part.name, label: part.label, count: part.count }))} /></details>)}
      {defects.length > 0 && <><h3>Catégories de défauts (test)</h3><CountBars label="Catégories de défauts" rows={defects} /></>}
    </> : <p className="inline-note">Le profil ne décrit aucune partition.</p>}
    <details className="explain"><summary>Rapport brut</summary><DataTree data={profile} /></details>
  </div>;
}

function QualityView({ report }: { report: unknown }) {
  const data = recordOf(report); const summary = recordOf(data.summary);
  const checks = checksOf(report); const failed = checks.filter((check) => check.status !== 'pass');
  const demo = Object.entries(recordOf(summary.demo_training_status)).map(([id, value]) => ({ id, label: DEMO_USE_FR[id] ?? id, count: numberOf(value), tone: DEMO_USE_TONE[id] ?? 'seg-grey' })).filter((part) => part.count > 0);
  const duplicates = numberOf(summary.n_exact_duplicate_groups) + numberOf(summary.n_pixel_duplicate_groups) + numberOf(summary.n_train_test_duplicate_groups) + numberOf(summary.n_train_test_pixel_duplicate_groups);
  return <div data-testid="quality-view">
    <div className="toolbar inline-note"><Badge tone={data.decision === 'PASS' ? 'green' : 'amber'}>{data.decision === 'PASS' ? 'Validation réussie' : String(data.decision ?? '—')}</Badge>
      <span>{checks.length - failed.length} contrôles réussis sur {checks.length}{failed.length ? ` · ${failed.length} à examiner` : ''}</span></div>
    <div className="mini-metrics"><div><span>Images valides</span><strong>{numberOf(summary.n_images_valid)} / {numberOf(summary.n_images)}</strong></div>
      <div><span>Normales</span><strong>{numberOf(summary.n_normal)}</strong></div><div><span>Anomalies</span><strong>{numberOf(summary.n_anomalous)}</strong></div>
      <div><span>Masques valides</span><strong>{numberOf(summary.n_masks_valid)} / {numberOf(summary.n_masks)}</strong></div>
      <div><span>Groupes de doublons</span><strong>{duplicates}</strong></div>
      <div><span>Erreurs · avertissements</span><strong>{numberOf(summary.n_issues_error)} · {numberOf(summary.n_issues_warning)}</strong></div></div>
    {checks.length > 0 && <><h3>Contrôles de qualité</h3><Checklist items={checks.map((check) => ({ text: check.label, met: check.status === 'pass' }))} /></>}
    {demo.length > 0 && <><h3>Usage des images dans l’entraînement de démonstration</h3><Stacked label="Usage des images dans l’entraînement" parts={demo} /></>}
    <details className="explain"><summary>Rapport brut</summary><DataTree data={report} /></details>
  </div>;
}

export function DataStudio() {
  const { client, can } = useWorkspace();
  const datasets = useResource('datasets', (signal) => client.get<{ datasets: Dataset[] }>('ms03', '/api/v1/datasets', { signal }));
  const [id, select] = useState('');
  const groupsOf = (list: Dataset[] | undefined) => ({ business: (list ?? []).filter((item) => datasetKind(item) === 'business'), qualification: (list ?? []).filter((item) => datasetKind(item) === 'qualification') });
  const groups = groupsOf(datasets.value?.datasets);
  const current = id || groups.business[0]?.dataset_id || datasets.value?.datasets[0]?.dataset_id || '';
  const dataset = datasets.value?.datasets.find((item) => item.dataset_id === current);
  const [report, tab] = useState<'profile' | 'quality'>('profile');
  const [publication, setPublication] = useState<unknown>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [version, setVersion] = useState('');
  const datasetPath = `/api/v1/catalogue/${encodeURIComponent(current)}/versions`;
  const detail = useResource(current ? `${current}:${report}` : null, (signal) =>
    client.get<unknown>('ms03', `/api/v1/datasets/${encodeURIComponent(current)}/${report}`, { signal }));
  const models = useResource(can('models:read') ? 'datastudio-models' : null, (signal) => client.get<Model[]>('ms04', '/v1/models', { signal }));
  // Three distinct states: 404 = this dataset was never published, 200 with no row = empty catalogue, anything else = catalogue unavailable.
  // The catalogue index is read first so that a never-published dataset does not trigger an expected 404; a 404 on the versions call
  // (race with a deletion) is still handled, and every other failure stays visible as "unavailable".
  const versions = useResource(current ? `${current}:versions` : null, async (signal) => {
    const index = await client.get<{ id: string }[]>('ms03', '/api/v1/catalogue?limit=100', { signal });
    if (!index.some((entry) => entry.id === current)) return { unpublished: true, rows: [] as Version[] };
    try { return { unpublished: false, rows: await client.get<Version[]>('ms03', datasetPath, { signal }) }; }
    catch (reason) { if (reason instanceof ApiError && reason.status === 404) return { unpublished: true, rows: [] as Version[] }; throw reason; }
  });
  const lineage = lineageOf(versions.value?.rows ?? []);
  const built = dataset && models.value ? modelsOfDataset(dataset, lineage, models.value) : [];
  async function publish(event: FormEvent) {
    event.preventDefault(); setPending(true); setError(''); setPublication(undefined);
    try {
      setPublication(await client.get('ms03', `${datasetPath}/${encodeURIComponent(version)}/publications`, { method: 'POST' }));
      versions.reload();
    } catch (reason) { setError(message(reason)); }
    finally { setPending(false); }
  }
  const entry = (item: Dataset) => <button className={item.dataset_id === current ? 'selected' : ''} key={item.dataset_id} onClick={() => { select(item.dataset_id); setPublication(undefined); setError(''); }}>
    <Database size={17} /><span>{datasetTitle(item)}<small>{item.license}</small></span></button>;
  return <>
    <Heading title="Data Studio" subtitle="Profil, validation et versions des jeux de données référencés par MS03." />
    <Status loading={datasets.loading} error={datasets.error} />
    <div className="detail-grid"><Panel title="Jeux de données">
      <nav className="entity-list" aria-label="Jeux de données">
        {groups.business.length > 0 && <><h3 className="group-title">Jeux métier ({groups.business.length})</h3>{groups.business.map(entry)}</>}
        {groups.qualification.length > 0 && <><h3 className="group-title">Jeux de qualification synthétiques ({groups.qualification.length})</h3>{groups.qualification.map(entry)}</>}
      </nav>
    </Panel><div className="stack">
      {dataset && <div className="toolbar inline-note" data-testid="dataset-kind"><Badge tone={datasetKind(dataset) === 'qualification' ? 'amber' : 'neutral'}>{datasetKind(dataset) === 'qualification' ? 'Qualification synthétique' : 'Jeu métier'}</Badge>
        <span>{dataset.description}</span></div>}
      <Panel title="Rapports MS03" aside={<div className="segmented"><button className={report === 'profile' ? 'selected' : ''} onClick={() => tab('profile')}>Profil</button>
        <button className={report === 'quality' ? 'selected' : ''} onClick={() => tab('quality')}>Qualité</button></div>}>
        <Status loading={detail.loading} error={detail.error} />
        {detail.value != null && (report === 'profile' ? <ProfileView profile={detail.value} /> : <QualityView report={detail.value} />)}
      </Panel>
      <Panel title="Versions DVC et filiation" aside={<GitBranch size={17} />}>
        <ol className="layers" aria-label="Couches de données"><li><b>Bronze</b><small>Archive brute : non exposée par l’API MS03</small></li><li><b>Silver</b><small>Images validées : non exposées par l’API MS03</small></li>
          <li className={lineage.length ? 'on' : ''}><b>Gold</b><small>{lineage.length ? `${lineage.length} version${lineage.length > 1 ? 's' : ''} publiée${lineage.length > 1 ? 's' : ''}` : 'Aucune version publiée'}</small></li></ol>
        <Status loading={versions.loading} error={versions.error ? `Catalogue indisponible : ${versions.error}` : undefined}
          empty={versions.value?.unpublished ? 'Ce jeu n’a jamais été publié dans le catalogue (aucune version).' : versions.value?.rows.length === 0 ? 'Catalogue vide : aucune version publiée pour ce jeu.' : undefined} />
        {lineage.length > 0 && <Timeline items={lineage.map((entry, index) => ({ id: entry.version, tone: index === lineage.length - 1 ? 'green' as const : 'neutral' as const,
          title: <code title={entry.version}>{entry.version.slice(0, 16)}…</code>, meta: entry.parent_version ? `Dérivée de ${entry.parent_version.slice(0, 12)}…` : 'Version d’origine (sans parent)',
          text: index === lineage.length - 1 ? 'Version la plus récente' : undefined }))} />}
        {built.length > 0 && <><h3>Modèles du registre construits sur ce jeu</h3><Table columns={['Modèle', 'Version Gold', 'DVC']} rows={built.map((item) => ({ id: item.model.id,
          cells: [<>{productLabel({ code: item.model.product, name: item.model.product })} · {algoLabel(item.model.algorithm)} v{item.model.version}{item.model.fixture && <> <Badge tone="amber">Fixture QA</Badge></>}</>,
            <code title={item.gold}>{item.gold.slice(0, 12)}…{item.published ? '' : ' (non publiée)'}</code>, <code>{item.dvc ? `${item.dvc.slice(0, 12)}…` : '—'}</code>] }))} /></>}
        {can('datasets:write') && current && <form className="inline-form" onSubmit={publish}>
          <label>Version Gold qualifiée<input value={version} onChange={(event) => setVersion(event.target.value.trim())} required pattern="[a-f0-9]{64}" maxLength={64} placeholder="64 caractères hexadécimaux" aria-describedby="gold-help" title="Empreinte SHA-256 de 64 caractères hexadécimaux en minuscules" />
            <small id="gold-help">Empreinte SHA-256 de la version Gold validée par Pandera ; elle se copie depuis la liste des importations.</small></label>
          <button className="button primary" disabled={pending}>{pending ? 'Publication…' : 'Publier'}</button>
        </form>}
        <Status error={error} />{publication != null && <details className="explain" open><summary>Résultat de la publication</summary><DataTree data={publication} /></details>}
      </Panel>
    </div></div>
    <Intake />
  </>;
}

type CohortKey = 'official' | 'primary' | 'evaluation';
const COHORT_ORDER: CohortKey[] = ['official', 'primary', 'evaluation'];
const STATUS_TONE: Record<string, 'green' | 'amber' | 'neutral'> = { DEPLOYED: 'green', APPROVED: 'amber', EVALUATED: 'neutral' };
const STATUS_FR: Record<string, string> = { DEPLOYED: 'Déployé (expérimental)', APPROVED: 'Approuvé', EVALUATED: 'Évalué' };
const shortId = (id: string | null | undefined) => id ? id.slice(0, 8) : '—';

function Comparison({ product, models }: { product: string; models: Model[] }) {
  const usable = models.filter((model) => COHORT_ORDER.some((key) => cohortsOf(model)[key]));
  const present = COHORT_ORDER.filter((key) => usable.some((model) => cohortsOf(model)[key]));
  const [cohort, setCohort] = useState<CohortKey>('official');
  const active = present.includes(cohort) ? cohort : present[0];
  if (!active) return <Status empty="Aucun modèle de ce produit ne porte de métriques d’évaluation." />;
  const rows = usable.map((model) => ({ model, data: cohortsOf(model)[active] })).filter((row): row is { model: Model; data: Cohort } => Boolean(row.data))
    .sort((a, b) => (b.data.auroc ?? -1) - (a.data.auroc ?? -1));
  const objectives = (rows[0]?.model.evidence as { objectives?: unknown } | undefined)?.objectives;
  const goal = (id: string) => criteriaOf(rows[0]?.data, objectives).find((item) => item.id === id)?.limit;
  const bars = (field: 'auroc' | 'ap' | 'recall' | 'precision' | 'fpr') => rows.map(({ model, data }): BarRow => {
    const ci = data.ci95?.[field]; const value = typeof data[field] === 'number' ? data[field] as number : null;
    return { id: `${model.id}:${field}`, label: `${algoLabel(model.algorithm)} v${model.version}`, value, star: model.evidence.candidate === true, ...(ci ? { ci } : {}) };
  });
  const p95 = rows.map(({ model, data }): BarRow => ({ id: `${model.id}:p95`, label: `${algoLabel(model.algorithm)} v${model.version}`, value: typeof data.p95_ms === 'number' ? data.p95_ms : null, star: model.evidence.candidate === true }));
  const latencyMax = Math.max(100, goal('p95_ms_max') ?? 0, ...p95.map((row) => row.value ?? 0));
  const ref = (id: string) => { const limit = goal(id); return limit === undefined ? {} : { reference: limit, referenceLabel: 'Objectif du registre' }; };
  return <div data-testid="ml-comparison">
    <div className="segmented" role="tablist" aria-label="Cohorte d’évaluation">{present.map((key) => <button key={key} role="tab" aria-selected={active === key} className={active === key ? 'selected' : ''} onClick={() => setCohort(key)}>{COHORT_LABEL[key]}</button>)}</div>
    <p className="inline-note">{COHORT_HELP[active]} ★ = candidat du registre. Les traits fins sont les intervalles de confiance à 95 %.</p>
    <div className="compare-grid">
      <div><h3>AUROC</h3><MetricBars label="AUROC par modèle" rows={bars('auroc')} {...ref('auroc_min')} /></div>
      <div><h3>Précision moyenne (AP)</h3><MetricBars label="AP par modèle" rows={bars('ap')} /></div>
      <div><h3>Rappel</h3><MetricBars label="Rappel par modèle" rows={bars('recall')} {...ref('recall_min')} /></div>
      <div><h3>Précision</h3><MetricBars label="Précision par modèle" rows={bars('precision')} /></div>
      <div><h3>Faux positifs (FPR) · plus bas = mieux</h3><MetricBars label="Taux de faux positifs par modèle" rows={bars('fpr')} {...ref('fpr_max')} /></div>
      <div><h3>Latence P95 (ms) · plus bas = mieux</h3><MetricBars label="Latence P95 par modèle" rows={p95} max={latencyMax} digits={0} {...(goal('p95_ms_max') ? { reference: goal('p95_ms_max'), referenceLabel: 'Objectif du registre' } : {})} /></div>
    </div>
    {active === 'evaluation' && <p className="notice notice-amber" role="note">Petit jeu synthétique de qualification ({rows[0]?.data.confusion ? Object.values(rows[0].data.confusion).reduce((n, v) => n + v, 0) : '—'} images) : il valide la chaîne technique, pas une performance industrielle.</p>}
    <span hidden>{product}</span>
  </div>;
}

function WhyCandidate({ models, product }: { models: Model[]; product: string }) {
  const info = candidateSummary(models);
  if (!info.lines.length) return <p className="inline-note">Ce produit est une fixture de qualification : aucun choix d’algorithme n’est à justifier.</p>;
  return <div data-testid="why-candidate">
    <p>{info.chosen ? <>Le registre désigne <strong>{algoLabel(info.chosen.algorithm)}</strong> comme candidat pour <strong>{productLabel({ code: product, name: product })}</strong>. </> : <>Aucun modèle de ce produit n’est désigné candidat par le registre. </>}
      Comparaison mesurée sur l’évaluation officielle :</p>
    <ul className="data-list">{info.lines.map((line) => <li key={line.id}>{line.algorithm} : AUROC {line.auroc === null ? '—' : fixedFr(line.auroc)}{line.candidate ? ' · candidat' : ''}</li>)}</ul>
    {info.qualification.length > 0 && <><h3>Restrictions scientifiques</h3><ul className="data-list">{info.qualification.map((item) => <li key={item}>{QUALIFICATION_FR[item] ?? item}</li>)}
      {info.limits.map((item) => <li key={item}>Limite déclarée : {limitationFr(item)}</li>)}</ul></>}
    {product === 'screw' && <p className="notice notice-amber" role="note">NO-GO scientifique : aucune décision automatique n’est prise pour ce produit ; le déploiement expérimental est bloqué.</p>}
  </div>;
}

function ModelDetail({ model }: { model: Model }) {
  const cohorts = cohortsOf(model); const evidence = model.evidence as Record<string, unknown>;
  const keys = COHORT_ORDER.filter((key) => cohorts[key]);
  const stage = stageIndex(model.status);
  const items = keys.flatMap((key) => criteriaOf(cohorts[key], evidence.objectives).map((item) => ({
    text: `${COHORT_LABEL[key]} · ${item.label} ${item.op} ${fixedFr(item.limit, item.unit ? 0 : 3)}${item.unit}`, met: item.ok, detail: item.value === null ? 'non mesuré' : `mesuré ${fixedFr(item.value, item.unit ? 0 : 3)}${item.unit}` })));
  const runs = [['Entraînement', evidence.l07_run_id], ['Évaluation', evidence.l08_run_id], ['Évaluation de qualification', evidence.evaluation_run_id]].filter((run): run is [string, string] => typeof run[1] === 'string');
  return <div data-testid="model-detail">
    <h3>{model.name}</h3>
    <div className="toolbar inline-note"><Badge tone={STATUS_TONE[model.status] ?? 'neutral'}>{STATUS_FR[model.status] ?? valueLabel(model.status)}</Badge>
      <Badge tone={model.fixture ? 'amber' : 'neutral'}>{model.fixture ? 'Fixture QA · données synthétiques' : 'Modèle métier'}</Badge>{evidence.candidate === true && <Badge tone="green">Candidat</Badge>}
      {typeof evidence.scientific_qualification === 'string' && <span className="muted">{QUALIFICATION_FR[evidence.scientific_qualification] ?? evidence.scientific_qualification}</span>}</div>
    {stage >= 0 && <Stepper steps={STAGES} current={stage} note="Approuver puis déployer exige un motif et des droits distincts ; le retour arrière rétablit la version précédente." />}
    {keys.length > 0 && <div className="compare-grid">{keys.map((key) => { const c = cohorts[key]!; return <div key={key}><h3>{COHORT_LABEL[key]}</h3>
      {c.confusion ? <Confusion {...c.confusion} /> : <p className="muted">Pas de matrice de confusion.</p>}
      <p className="inline-note">{typeof c.auroc === 'number' && <>AUROC {fixedFr(c.auroc)} · </>}{typeof c.recall === 'number' && <>rappel {fixedFr(c.recall)} · </>}{typeof c.fpr === 'number' && <>FPR {fixedFr(c.fpr)}</>}</p></div>; })}</div>}
    {items.length > 0 && <><h3>Objectifs du registre</h3><Checklist items={items} /></>}
    <h3>Traçabilité</h3>
    <dl className="data-tree"><div><dt>Empreinte du modèle</dt><dd><code className="break-anywhere">{model.sha256}</code></dd></div>
      {typeof evidence.gold_version === 'string' && <div><dt>Version Gold</dt><dd><code className="break-anywhere">{evidence.gold_version}</code></dd></div>}
      {typeof evidence.gold_dvc === 'string' && <div><dt>DVC</dt><dd><code>{evidence.gold_dvc}</code></dd></div>}
      {runs.map(([label, run]) => <div key={label}><dt>Run MLflow · {label}</dt><dd><code>{run}</code></dd></div>)}</dl>
    <details className="explain"><summary>Configuration et métriques brutes</summary><DataTree data={{ configuration: evidence.configuration, metrics: evidence.metrics }} /></details>
  </div>;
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
  const key = product || (products.value ? productChoices(products.value).business[0]?.code : '') || products.value?.[0]?.code || '';
  const route = `/v1/deployments/experimental/${encodeURIComponent(key)}`;
  const deployments = useResource(key ? `deployment:${key}` : null, (signal) => client.get<Deploy[]>('ms04', route, { signal }));
  const newest = deployments.value?.reduce<Deploy | undefined>((latest, record) =>
    !latest || record.generation > latest.generation ? record : latest, undefined);
  const available = models.value?.filter((model) => model.product === key) ?? [];
  const isQa = available.length > 0 && available.every((model) => model.fixture);
  const version = (id: string | null) => { const model = models.value?.find((entry) => entry.id === id); return model ? `${algoLabel(model.algorithm)} v${model.version}` : shortId(id); };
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
        {products.value && <ProductOptions products={products.value} />}
      </select></label>} />
    <Status loading={models.loading || products.loading} error={models.error || products.error} />
    {isQa && <p className="notice notice-amber" role="note" data-testid="ml-qa-note"><Badge tone="amber">Fixture QA</Badge> Ce produit a été créé par les essais automatiques : ses modèles sont entraînés sur des données synthétiques et n’appartiennent pas au périmètre métier.</p>}
    {available.length > 0 && <Panel title={`Comparatif des modèles · ${productLabel({ code: key, name: key })}`}><Comparison product={key} models={available} /></Panel>}
    {available.length > 0 && <Panel title="Choix de l’algorithme et restrictions"><WhyCandidate models={available} product={key} /></Panel>}
    <div className="detail-grid"><Panel title="Versions enregistrées"><div className="entity-list">{available.map((model) =>
      <button key={model.id} className={selected?.id === model.id ? 'selected' : ''} onClick={() => select(model)}><GitBranch size={17} /><span>{algoLabel(model.algorithm).split(' (')[0]} · v{model.version}<small>{STATUS_FR[model.status] ?? valueLabel(model.status)}{model.fixture ? ' · fixture QA' : ''}</small></span></button>)}
      {!available.length && !models.loading && <Status empty="Aucun modèle enregistré pour ce produit." />}</div>
    </Panel><div className="stack">
      <Panel title="Qualification du modèle" aside={selected && <Badge tone="green">v{selected.version}</Badge>}>
        {selected ? <ModelDetail model={selected} /> : <Status empty="Sélectionnez une version pour consulter ses métriques, ses objectifs et sa traçabilité." />}
      </Panel>
      <Panel title="Déploiement expérimental" aside={key === 'screw' && <Badge tone="amber">NO-GO scientifique</Badge>}>
        <Status loading={deployments.loading} error={deployments.error || error} />
        <p className="inline-note">Cycle : un modèle évalué est approuvé, puis déployé en environnement expérimental. Un retour arrière rétablit la version précédente et crée une nouvelle génération ; rien n’est jamais effacé.</p>
        {!!deployments.value?.length && <Timeline items={[...deployments.value].sort((a, b) => b.generation - a.generation).map((record) => ({ id: String(record.generation),
          tone: record.generation === newest?.generation ? 'green' as const : 'neutral' as const,
          title: <>Génération {record.generation} · {record.kind === 'rollback' ? 'Retour arrière' : valueLabel(record.kind)} → {version(record.model_id)}</>,
          meta: `${dateTime(record.at)}${record.previous_id ? ` · précédente : ${version(record.previous_id)}` : ''}`, text: record.reason }))} />}
        {deployments.value && !deployments.value.length && <p className="muted">Aucun déploiement expérimental pour ce produit.</p>}
        {key !== 'screw' && (can('models:deploy') || can('models:publish')) && <div className="form-grid">
          <label>Version<select value={proposal} onChange={(event) => setProposal(event.target.value)}><option value="">Sélectionner</option>
            {available.map((entry) => <option value={entry.id} key={entry.id}>{algoLabel(entry.algorithm).split(' (')[0]} v{entry.version} · {STATUS_FR[entry.status] ?? valueLabel(entry.status)}</option>)}</select></label>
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
