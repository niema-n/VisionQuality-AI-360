import { Bot, CircleStop, FileUp, Plus, Send, Shield } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ApiError, json, message, type Account, type Service, type Session } from './api';
import { dateTime } from './domain';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Panel, Status, Table } from './ui';
import { roleLabel } from './labels';
import { limitationLabel, paragraphs, statusLabel } from './assistant-text';
import { ProductOptions } from './product-options';
import type { Product } from './domain';
import { permissionMatrix } from './rbac';
import { KEY_STATE_LABEL, daysLeft, keyState, offeredScopes, validLifetime, type IssuedKey } from './api-keys';
const ROOMS_SHOWN = 5;
const SESSIONS_SHOWN = 10;

type Reference = { service: string; tool: string; route: string; retrieved_at: string; sha256: string };
type AnswerTable = { title: string; columns: string[]; rows: string[][]; note?: string | null };
type Reply = { answer: string; status: string; sources: Reference[]; facts: { source: Reference; data: unknown }[];
  hypotheses: string[]; recommendations: string[]; limitations: string[];
  tables?: AnswerTable[]; observations?: string[] };
type ApiKeyRow = { id: string; account_id: string; prefix: string; scopes: string[]; expires_at: string; revoked_at: string | null;
  rotated_from: string | null; last_used_at: string | null };
type Conversation = { id: string; title: string; updated_at: string; turns?: { sequence: number; message: string; reply: Reply }[] };
const assistantServices: { service: Service; label: string; permission: string }[] = [
  { service: 'ms04', label: 'Catalogue et modèles', permission: 'models:read' },
  { service: 'ms01', label: 'Inspections archivées', permission: 'inspections:read' },
  { service: 'ms02', label: 'Vision', permission: 'inspections:read' },
  { service: 'ms03', label: 'Jeux de données', permission: 'datasets:read' },
  { service: 'ms05', label: 'Qualité et prévisions', permission: 'quality:read' },
];

async function attachment(file: File) {
  const types: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg',
    txt: 'text/plain', md: 'text/markdown', csv: 'text/csv', pdf: 'application/pdf' };
  const media_type = types[file.name.split('.').at(-1)?.toLowerCase() ?? ''];
  if (!media_type || file.size > (media_type.startsWith('image/') ? 1024 ** 2 : 256 * 1024)) {
    throw new Error('Pièce jointe hors format ou hors limite MS06.');
  }
  const data = new Uint8Array(await file.arrayBuffer());
  let text = '';
  for (let offset = 0; offset < data.length; offset += 8192) text += String.fromCharCode(...data.subarray(offset, offset + 8192));
  return { media_type, content_base64: btoa(text) };
}

function Answer({ reply }: { reply: Reply }) {
  const status = statusLabel(reply.status);
  const evidence = reply.facts.length + reply.sources.length;
  return <div className="assistant-answer"><Badge tone={status.tone}>{status.text}</Badge>
    {paragraphs(reply.answer).map((line) => <p key={line}>{line}</p>)}
    {reply.tables?.map((table) => <section key={table.title} className="answer-table"><strong>{table.title}</strong>
      <Table columns={table.columns} rows={table.rows.map((cells, index) => ({ id: `${table.title}:${index}`, cells }))} />
      {table.note && <small className="muted">{table.note}</small>}</section>)}
    {!!reply.observations?.length && <section><strong>Observations visuelles</strong><ul>{reply.observations.map((line) => <li key={line}>{line}</li>)}</ul></section>}
    {!!reply.hypotheses.length && <section><strong>Hypothèses (non établies)</strong><ul>{reply.hypotheses.map((line) => <li key={line}>{line}</li>)}</ul></section>}
    {!!reply.recommendations.length && <section><strong>Recommandations</strong><ul>{reply.recommendations.map((line) => <li key={line}>{line}</li>)}</ul></section>}
    {!!reply.limitations.length && <section><strong>Limites</strong><ul>{reply.limitations.map((code) => <li key={code}>{limitationLabel(code)}</li>)}</ul></section>}
    {!!evidence && <details className="evidence"><summary>Preuves techniques ({reply.facts.length} jeu{reply.facts.length > 1 ? 'x' : ''} de données, {reply.sources.length} source{reply.sources.length > 1 ? 's' : ''})</summary>
      {reply.facts.map((fact, index) => <details key={`${fact.source.sha256}:${index}`}><summary>Données · {fact.source.tool}</summary><DataTree data={fact.data} /></details>)}
      {!!reply.sources.length && <section className="citations"><strong>Sources et empreintes SHA-256</strong>{reply.sources.map((source, i) => <details key={`${source.sha256}:${i}`}>
        <summary>{source.service.toUpperCase()} · {source.tool}</summary><code className="break-anywhere">{source.route}</code><small>{dateTime(source.retrieved_at)} · SHA-256 {source.sha256}</small></details>)}</section>}
    </details>}
  </div>;
}

export function Assistant() {
  const { client, can } = useWorkspace();
  const [allRooms, setAllRooms] = useState(false);
  const rooms = useResource('conversations', (signal) => client.get<Conversation[]>('ms06', '/v1/conversations', { signal }));
  const [selected, select] = useState<string | null>(null);
  const current = selected ?? rooms.value?.[0]?.id;
  const history = useResource(current ? `conversation:${current}` : null, (signal) => client.get<Conversation>('ms06', `/v1/conversations/${current}`, { signal }));
  const [text, setText] = useState('');
  const [title, setTitle] = useState('');
  const [file, setFile] = useState<File>();
  const [product, setProduct] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [latest, setLatest] = useState<{ id: string; sequence: number; reply: Reply }>();
  const serviceOptions = assistantServices.filter(({ permission }) => can(permission));
  const [scope, setScope] = useState<Service | 'all' | ''>(serviceOptions.length > 1 ? 'all' : serviceOptions[0]?.service ?? '');
  const products = useResource(can('models:read') ? 'assistant-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const abort = useRef<AbortController | undefined>(undefined);
  const [cancelling, setCancelling] = useState(false);
  const [notice, setNotice] = useState('');
  useEffect(() => () => abort.current?.abort(), []);
  async function createRoom(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const room = await client.get<Conversation>('ms06', '/v1/conversations', json({ title }));
      select(room.id); setTitle(''); rooms.reload();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!current) return;
    const form = event.currentTarget;
    const request = new AbortController(); abort.current = request;
    setError(''); setNotice(''); setBusy(true);
    try {
      const body = { message: text, ...(file ? { attachment: await attachment(file) } : {}),
        ...(file && product && file.type.startsWith('image/') ? { product } : {}) };
      const options = json(body);
      const everything = serviceOptions.map(({ service }) => service);
      const services: Service[] = body.product ? ['ms02'] : file || !scope ? [] : scope === 'all' ? everything : [scope];
      const reply = await client.get<Reply>('ms06', `/v1/conversations/${current}/turns`, { ...options,
        headers: { 'Content-Type': 'application/json', ...await client.delegated(services) }, signal: request.signal });
      setLatest({ id: current, sequence: (history.value?.turns?.at(-1)?.sequence ?? 0) + 1, reply });
      form.reset(); setText(''); setFile(undefined); setProduct(''); history.reload(); rooms.reload();
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === 'turn_cancelled') setNotice('Traitement annulé côté serveur. La demande n’a pas été ajoutée à la conversation.');
      else setError(message(failure));
    }
    finally { if (abort.current === request) abort.current = undefined; setBusy(false); }
  }
  async function cancel() {
    if (!current) return;
    setCancelling(true);
    try { await client.get('ms06', `/v1/conversations/${current}/turns/current`, { method: 'DELETE' }); }
    catch (failure) {
      // 404: no turn is registered yet or it just finished. Stop waiting in the browser instead.
      if (failure instanceof ApiError && failure.status === 404) abort.current?.abort();
      else setError(message(failure));
    }
    finally { setCancelling(false); }
  }
  return <>
    <Heading title="Assistant IA" subtitle="Analyse multimodale et consultation des sources métier autorisées." />
    <div className="detail-grid"><Panel title="Conversations" aside={<Bot size={18} />}>
      <Status loading={rooms.loading} error={rooms.error} />
      <div className="entity-list">{(allRooms ? rooms.value : rooms.value?.slice(0, ROOMS_SHOWN))?.map((room) => <button className={room.id === current ? 'selected' : ''} key={room.id} onClick={() => select(room.id)} disabled={busy}>
        <span>{room.title}<small>{dateTime(room.updated_at)}</small></span></button>)}</div>
      {!!rooms.value && rooms.value.length > ROOMS_SHOWN && <button type="button" className="text-button" onClick={() => setAllRooms(!allRooms)}>{allRooms ? 'Réduire la liste' : `Afficher toutes les conversations (${rooms.value.length})`}</button>}
      {can('diagnostics:create') && <form className="stack compact" onSubmit={createRoom}><label>Titre<input value={title} onChange={(event) => setTitle(event.target.value)} required maxLength={100} /></label>
        <button className="button secondary" disabled={busy}><Plus size={16} />Nouvelle conversation</button></form>}
    </Panel><Panel title={history.value?.title ?? 'Conversation'} aside={<Badge>MS06 · modèle local</Badge>}>
      <Status loading={history.loading} error={history.error || error} empty={!current ? 'Ouvrez ou créez une conversation.' : undefined} />
      <div className="conversation">{history.value?.turns?.map((turn) => <article key={turn.sequence}>
        <div className="user-message">{turn.message}</div><Answer reply={latest && latest.id === current && latest.sequence === turn.sequence ? latest.reply : turn.reply} />
      </article>)}</div>
      {busy && <Status loading />}
      {notice && <p className="notice" role="status">{notice}</p>}
      {current && can('diagnostics:create') && <form className="stack compact composer" onSubmit={ask}>
        <label>Question<textarea required maxLength={1600} value={text} placeholder="Quels produits sont enregistrés ?" onChange={(event) => setText(event.target.value)} disabled={busy} /></label>
        {!file && <label>Source métier<select aria-label="Source métier" value={scope} disabled={busy} onChange={(event) => setScope(event.target.value as Service | 'all' | '')}>
          {serviceOptions.length > 1 && <option value="all">Toutes les sources autorisées</option>}
          {serviceOptions.map(({ service, label }) => <option key={service} value={service}>{label}</option>)}
          <option value="">Aucune source déléguée</option>
        </select></label>}
        {file?.type.startsWith('image/') && <label>Produit pour l’inférence (facultatif)
          {products.value ? <select value={product} onChange={(event) => setProduct(event.target.value)}><ProductOptions products={products.value} blank="Aucun produit : description visuelle seule" /></select>
            : <input value={product} onChange={(event) => setProduct(event.target.value)} pattern="[a-z0-9][a-z0-9_\-]{0,39}" />}
          <small className="muted">Sans produit, l’assistant décrit l’image sans deviner sa nature ni lancer de modèle spécialisé.</small></label>}
        <div className="toolbar"><label className="button secondary file-button"><FileUp size={17} />{file?.name ?? 'Joindre un fichier'}
          <input type="file" accept=".png,.jpg,.jpeg,.txt,.md,.csv,.pdf" aria-label="Pièce jointe" disabled={busy} onChange={(event) => setFile(event.target.files?.[0])} /></label>
          <button className="button primary" disabled={busy}><Send size={16} />Envoyer</button>
          {busy && <button type="button" className="button secondary" disabled={cancelling} onClick={() => void cancel()}><CircleStop size={16} />{cancelling ? 'Annulation…' : 'Annuler le traitement'}</button>}
        </div>
      </form>}
    </Panel></div>
  </>;
}

function RoleMatrix({ roles, current }: { roles: Record<string, string[]>; current: string | null }) {
  const matrix = permissionMatrix(roles);
  return <div className="table-scroll"><table className="rbac-matrix"><caption>{matrix.total} permissions, {matrix.roles.length} rôles. Une coche indique que le rôle détient le droit.</caption>
    <thead><tr><th>Permission</th>{matrix.roles.map((role) => <th key={role} className={role === current ? 'current-role' : ''}>{roleLabel(role)}{role === current && <small>votre rôle</small>}</th>)}</tr></thead>
    {matrix.groups.map((group) => <tbody key={group.domain}><tr className="group-row"><th colSpan={matrix.roles.length + 1}>{group.domain}</th></tr>
      {group.rows.map((row) => <tr key={row.permission}><td><code>{row.permission}</code></td>{row.has.map((has, index) =>
        <td key={matrix.roles[index]} className={has ? 'granted' : 'denied'} aria-label={`${roleLabel(matrix.roles[index])} : ${has ? 'autorisé' : 'non autorisé'}`}>{has ? '✓' : '–'}</td>)}</tr>)}
    </tbody>)}
  </table></div>;
}

export function Administration({ onLogout }: { onLogout: () => void }) {
  const { client, can, profile } = useWorkspace();
  const list = useResource(can('users:read') || can('users:manage') ? 'users' : null, (signal) => client.get<Account[]>('ms07', '/v1/users', { signal }));
  const roles = useResource(can('roles:manage') || can('users:manage') ? 'roles' : null, (signal) => client.get<Record<string, string[]>>('ms07', '/v1/roles', { signal }));
  const keys = useResource(can('users:manage') ? 'api-keys' : null, (signal) => client.get<ApiKeyRow[]>('ms07', '/v1/api-keys', { signal }));
  const [issued, setIssued] = useState<IssuedKey | null>(null);
  const [identity, setIdentity] = useState('');
  const [sessionLimit, setSessionLimit] = useState(SESSIONS_SHOWN);
  const [showDisabled, setShowDisabled] = useState(false);
  const sessions = useResource('sessions', (signal) => client.get<Session[]>('ms07', '/v1/sessions', { signal }));
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [busy, setBusy] = useState(false);
  async function perform(callback: () => Promise<unknown>, confirmation: string) {
    setBusy(true); setError(''); setSuccess('');
    try { await callback(); setSuccess(confirmation); }
    catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget; const payload = new FormData(form);
    if (payload.get('replacement') !== payload.get('confirmation')) { setError('La confirmation diffère du nouveau mot de passe.'); return; }
    await perform(async () => {
      await client.get('ms07', '/v1/auth/password', { ...json({ current_password: payload.get('current'), new_password: payload.get('replacement') }), method: 'PUT' });
      form.reset(); onLogout();
    }, 'Mot de passe modifié. Reconnectez-vous.');
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget; const payload = new FormData(form);
    await perform(async () => {
      await client.get('ms07', '/v1/users', json({ username: payload.get('username'), password: payload.get('password') }));
      form.reset(); list.reload();
    }, 'Utilisateur enregistré avec le rôle viewer.');
  }
  return <>
    <Heading title="Administration" subtitle="Compte, sessions MS07 et administration des accès selon votre rôle." />
    <Status error={error} />{success && <p className="notice" role="status"><Shield size={16} />{success}</p>}
    <Panel title="Sessions MS07" aside={<button className="text-button" onClick={onLogout}>Déconnecter cet espace</button>}>
      <Status loading={sessions.loading} error={sessions.error} />
      {sessions.value && <Table columns={['Audience', 'Expiration', 'État', 'Action']} rows={sessions.value.slice(0, sessionLimit).map((session) => ({
        id: session.id, cells: [session.audience, dateTime(session.expires_at), <Badge tone={session.revoked_at ? 'neutral' : 'green'}>{session.revoked_at ? 'Révoquée' : 'Créée'}</Badge>,
          session.revoked_at ? '—' : <button className="text-button" disabled={busy} onClick={() => {
            if (window.confirm(`Révoquer la session ${session.audience} ? Elle cessera de fonctionner immédiatement.`)) void perform(async () => {
              await client.get('ms07', `/v1/sessions/${session.id}`, { method: 'DELETE' }); sessions.reload();
            }, 'Session révoquée.');
          }}>Révoquer</button>],
      }))} />}
      {!!sessions.value && sessions.value.length > sessionLimit && <button type="button" className="text-button" onClick={() => setSessionLimit(sessionLimit + SESSIONS_SHOWN)}>Afficher plus ({sessions.value.length - sessionLimit} restantes)</button>}
    </Panel>
    {can('users:manage') && <Panel title="Créer un utilisateur"><form className="form-grid" onSubmit={create}>
      <label>Identifiant<input name="username" minLength={3} maxLength={64} required autoComplete="off" /></label>
      <label>Mot de passe initial<input name="password" type="password" minLength={15} maxLength={128} required autoComplete="new-password" /></label>
      <button className="button primary" disabled={busy}>Créer le compte</button>
    </form></Panel>}
    <Panel title="Mon mot de passe"><form className="form-grid" onSubmit={changePassword}>
      <label>Mot de passe actuel<input name="current" type="password" maxLength={128} required autoComplete="current-password" /></label>
      <label>Nouveau mot de passe<input name="replacement" type="password" minLength={15} maxLength={128} required autoComplete="new-password" /></label>
      <label>Confirmation<input name="confirmation" type="password" minLength={15} maxLength={128} required autoComplete="new-password" /></label>
      <button className="button primary" disabled={busy}>Modifier</button>
      <p className="inline-note">Le changement révoque toutes vos sessions, y compris celle-ci.</p>
    </form></Panel>
    {(can('users:read') || can('users:manage')) && <Panel title="Utilisateurs"><Status loading={list.loading} error={list.error} />
      {!!list.value?.some((user) => user.disabled_at) && <label className="check-label"><input type="checkbox" checked={showDisabled} onChange={(event) => setShowDisabled(event.target.checked)} />Afficher les comptes désactivés ({list.value.filter((user) => user.disabled_at).length})</label>}
      {list.value && <Table columns={['Identifiant', 'Type', 'Rôle', 'État', 'Action']} rows={list.value.filter((user) => showDisabled || !user.disabled_at).map((user) => ({ id: user.id,
        cells: [<strong>{user.username}</strong>, user.kind, user.kind === 'user' && user.id !== profile.account.id && !user.disabled_at && can('roles:manage') && roles.value ?
          <select aria-label={`Rôle de ${user.username}`} value={user.role ?? ''} disabled={busy} onChange={(event) => {
            const role = event.target.value;
            if (!window.confirm(`Attribuer le rôle « ${roleLabel(role)} » à ${user.username} ?`)) { list.reload(); return; }
            void perform(async () => { await client.get('ms07', `/v1/users/${user.id}/role`, { ...json({ role }), method: 'PUT' }); list.reload(); }, 'Rôle mis à jour.');
          }}>{Object.keys(roles.value).map((role) => <option value={role} key={role}>{roleLabel(role)}</option>)}</select> : user.role ? roleLabel(user.role) : '—',
        <Badge tone={user.disabled_at ? 'amber' : 'green'}>{user.disabled_at ? 'Désactivé' : 'Actif'}</Badge>,
        user.kind === 'user' && user.id !== profile.account.id && can('users:manage') ? (user.disabled_at ?
          <button className="text-button" disabled={busy} onClick={() => void perform(async () => {
            await client.get('ms07', `/v1/users/${user.id}/enabled`, { method: 'PUT' }); list.reload();
          }, 'Compte réactivé. Les anciennes sessions restent révoquées.')}>Réactiver</button> :
          <button className="text-button" disabled={busy} onClick={() => {
            if (window.confirm(`Désactiver le compte ${user.username} et révoquer ses sessions ?`)) void perform(async () => {
              await client.get('ms07', `/v1/users/${user.id}/disabled`, { method: 'PUT' }); list.reload();
            }, 'Compte désactivé.');
          }}>Désactiver</button>) : '—'],
      }))} />}
    </Panel>}
    {can('users:manage') && <Panel title="Clés d’API des identités techniques" aside={<Badge>{keys.value ? `${keys.value.filter((key) => !key.revoked_at).length} actives` : 'MS07'}</Badge>}>
      <Status loading={keys.loading} error={keys.error} empty={keys.value && !keys.value.length ? 'Aucune clé d’API enregistrée.' : undefined} />
      {!!keys.value?.length && <Table columns={['Préfixe', 'Identité technique', 'Portées', 'Expiration', 'Dernier usage', 'État', 'Action']} rows={keys.value.map((key) => ({ id: key.id, cells: [
        <code>{key.prefix}…</code>, list.value?.find((account) => account.id === key.account_id)?.username ?? '—', key.scopes.join(', ') || '—',
        dateTime(key.expires_at), key.last_used_at ? dateTime(key.last_used_at) : 'Jamais',
        <Badge tone={keyState(key) === 'active' ? 'green' : 'neutral'}>{KEY_STATE_LABEL[keyState(key)]}{keyState(key) === 'active' ? ` · ${daysLeft(key.expires_at)} j` : ''}</Badge>,
        keyState(key) !== 'active' ? '—' : <span className="row-actions"><button className="text-button" disabled={busy} onClick={() => {
          if (window.confirm(`Remplacer la clé ${key.prefix}… ? L’ancienne reste valable 5 minutes, puis cesse de fonctionner.`)) void perform(async () => {
            const created = await client.get<{ api_key: string; prefix: string; expires_at: string }>('ms07', `/v1/api-keys/${key.id}/rotation`, json({ grace_seconds: 300, ttl_days: 30 }));
            setIssued({ secret: created.api_key, prefix: created.prefix, expires_at: created.expires_at, kind: 'rotated' }); keys.reload();
          }, 'Clé remplacée : copiez le nouveau secret ci-dessus, il ne sera plus affiché.');
        }}>Remplacer</button><button className="text-button" disabled={busy} onClick={() => {
          if (window.confirm(`Révoquer la clé ${key.prefix}… ? Le service qui l’utilise cessera de s’authentifier immédiatement.`)) void perform(async () => {
            await client.get('ms07', `/v1/api-keys/${key.id}`, { method: 'DELETE' }); keys.reload();
          }, 'Clé d’API révoquée.');
        }}>Révoquer</button></span>] }))} />}
      {issued && <div className="notice secret-once" role="alert" data-testid="issued-key"><Shield size={16} /><div>
        <strong>{issued.kind === 'created' ? 'Clé créée' : 'Nouvelle clé'} ({issued.prefix}…) — ce secret ne sera plus jamais affiché.</strong>
        <code className="break-anywhere" data-testid="issued-secret">{issued.secret}</code>
        <div className="toolbar"><button type="button" className="button secondary" onClick={() => void navigator.clipboard.writeText(issued.secret)}>Copier</button>
          <button type="button" className="button primary" onClick={() => setIssued(null)}>J’ai copié le secret</button></div></div></div>}
      {(() => {
        const identities = (list.value ?? []).filter((account) => account.kind === 'service' && offeredScopes(account).length);
        const chosen = identities.find((account) => account.id === identity) ?? identities[0];
        return identities.length ? <form className="form-grid" onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget); const days = Number(form.get('ttl'));
          const scopes = form.getAll('scope').map(String);
          if (!chosen || !scopes.length) { setError('Choisissez au moins une portée.'); return; }
          if (!validLifetime(days)) { setError('La durée de vie doit être comprise entre 1 et 90 jours.'); return; }
          void perform(async () => {
            const created = await client.get<{ api_key: string; prefix: string; expires_at: string }>('ms07', '/v1/api-keys', json({ account_id: chosen.id, scopes, ttl_days: days }));
            setIssued({ secret: created.api_key, prefix: created.prefix, expires_at: created.expires_at, kind: 'created' }); keys.reload();
          }, 'Clé créée : copiez le secret ci-dessus, il ne sera plus affiché.');
        }}>
          <label>Identité technique<select value={chosen?.id ?? ''} onChange={(event) => setIdentity(event.target.value)} aria-label="Identité technique">
            {identities.map((account) => <option key={account.id} value={account.id}>{account.username}</option>)}</select></label>
          <fieldset className="scope-set"><legend>Portées</legend>{chosen && offeredScopes(chosen).map((scope) =>
            <label className="check-label" key={`${chosen.id}:${scope}`}><input type="checkbox" name="scope" value={scope} defaultChecked />{scope}</label>)}</fieldset>
          <label>Durée de vie (jours)<input name="ttl" type="number" min={1} max={90} defaultValue={30} required /></label>
          <button className="button primary" disabled={busy}>Créer une clé</button>
        </form> : null;
      })()}
      <p className="inline-note">Le secret n’apparaît qu’une fois, à la création ou au remplacement ; il n’est ni journalisé ni conservé par le portail. Les portées proposées sont celles de l’identité technique.</p>
    </Panel>}
    <Panel title="Rôles et permissions" aside={<Badge>{profile.account.role ? roleLabel(profile.account.role) : 'sans rôle'}</Badge>}><Status error={roles.error} loading={roles.loading} />
      {roles.value ? <RoleMatrix roles={roles.value} current={profile.account.role} /> :
        <div className="flex flex-wrap gap-2">{profile.permissions.map((permission) => <Badge key={permission}>{permission}</Badge>)}</div>}
    </Panel>
  </>;
}
