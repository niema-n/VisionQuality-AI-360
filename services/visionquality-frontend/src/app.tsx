import { Activity, Aperture, ArrowUpRight, Bot, CircleHelp, ClipboardList, Database, FlaskConical, LayoutDashboard,
  LogOut, Menu, Radio, ScanLine, Shield, TrendingUp, UserRound, X } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { Client, message, type Profile } from './api';
import { Administration, Assistant } from './assistant-admin';
import { Dashboard } from './dashboard';
import { sourceLabel, type Source } from './domain';
import { ImageInspection, LiveInspection } from './inspection';
import { History } from './operations';
import { Quality } from './quality-intelligence';
import { PredictiveQuality } from './predictive-panel';
import { roleLabel } from './labels';
import { Workspace } from './state';
import { Catalogue, DataStudio, MLStudio } from './studios';
import { Badge, Brand, Status } from './ui';

const navigation = [
  { title: 'Pilotage', links: [
    { id: 'dashboard', title: 'Vue d’ensemble', icon: LayoutDashboard, permission: '' },
    { id: 'catalogue', title: 'Catalogue produits', icon: Aperture, permission: 'models:read' },
  ] },
  { title: 'Opérations', links: [
    { id: 'inspection', title: 'Inspection image', icon: ScanLine, permission: 'inspections:create' },
    { id: 'live', title: 'Inspection en direct', icon: Radio, permission: 'inspections:create' },
    { id: 'history', title: 'Historique & révisions', icon: ClipboardList, permission: 'inspections:read' },
  ] },
  { title: 'Intelligence', links: [
    { id: 'quality', title: 'Quality Intelligence', hint: 'Dérive, alertes et prévisions qualité', icon: Activity, permission: 'quality:read' },
    { id: 'predictive', title: 'Qualité prédictive', icon: TrendingUp, permission: 'quality:read' },
    { id: 'data', title: 'Data Studio', hint: 'Jeux de données et versions publiées', icon: Database, permission: 'datasets:read' },
    { id: 'ml', title: 'ML Studio', hint: 'Modèles, registre et déploiements', icon: FlaskConical, permission: 'models:read' },
    { id: 'assistant', title: 'Assistant IA', icon: Bot, permission: 'diagnostics:read' },
  ] },
  { title: 'Paramètres', links: [
    { id: 'admin', title: 'Administration', icon: Shield, permission: '' },
  ] },
];

function Login({ client, onLogin }: { client: Client; onLogin: (profile: Profile) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const form = event.currentTarget;
    const data = new FormData(form);
    try {
      const profile = await client.login(String(data.get('username')), String(data.get('password')));
      form.reset(); onLogin(profile);
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <main className="login-layout">
    <aside className="login-art"><Brand /><div className="login-art-center"><div className="scan-mark"><ScanLine size={148} strokeWidth={1.05} /></div>
      <h1>Inspection &<br />qualité industrielle</h1><p>Un espace de travail pour examiner les résultats, suivre les produits et réviser les inspections.</p></div></aside>
    <section className="login-content"><div className="login-form"><div className="login-mobile"><Brand /></div>
      <span className="login-icon"><Shield size={24} /></span><h1>Connexion</h1><p>Utilisez votre compte VisionQuality.</p>
      <form onSubmit={authenticate} className="stack"><label>Identifiant<input name="username" autoComplete="username" required disabled={busy} /></label>
        <label>Mot de passe<input name="password" type="password" autoComplete="current-password" required disabled={busy} /></label>
        <Status error={error} /><button className="button primary login-button" disabled={busy}>{busy ? 'Ouverture de session…' : 'Se connecter'}<ArrowUpRight size={17} /></button>
      </form><div className="login-footer"><CircleHelp size={15} /> L’accès aux modules dépend du rôle attribué par MS07.</div>
    </div></section>
  </main>;
}

const client = new Client();
let restoration: Promise<Profile | undefined> | undefined;

export function App() {
  const [profile, setProfile] = useState<Profile>();
  const [restoring, setRestoring] = useState(true);
  const [source, setSource] = useState<Source>('operational');
  const [route, setRoute] = useState(() => window.location.hash.slice(1) || 'dashboard');
  const [drawer, setDrawer] = useState(false);
  const [assistantVisited, setAssistantVisited] = useState(false);
  useEffect(() => {
    const changed = () => { setRoute(window.location.hash.slice(1) || 'dashboard'); setDrawer(false); };
    window.addEventListener('hashchange', changed);
    return () => window.removeEventListener('hashchange', changed);
  }, []);
  useEffect(() => { if (route === 'assistant') setAssistantVisited(true); }, [route]);
  useEffect(() => {
    // One shared promise: the single-use refresh token must never be spent twice.
    void (restoration ??= client.restore()).then((resumed) => { if (resumed) setProfile(resumed); }).finally(() => setRestoring(false));
  }, []);
  function open(page: string) { window.location.hash = page; setRoute(page); setDrawer(false); }
  if (restoring) return <main className="login-layout"><div className="notice" role="status">Restauration de la session…</div></main>;
  if (!profile) return <Login client={client} onLogin={setProfile} />;
  const can = (permission: string) => profile.permissions.includes(permission);
  const groups = navigation.map((group) => ({ ...group, links: group.links.filter(({ permission }) => !permission || can(permission)) }));
  const page = groups.flatMap(({ links }) => links).find(({ id }) => id === route) ?? groups[0].links[0];
  function logout() { setProfile(undefined); open('dashboard'); void client.logout(); }
  return <Workspace value={{ client, profile, source, setSource, can, open }}>
    <div className="app-shell">
      {drawer && <button className="drawer-overlay" aria-label="Fermer le menu" onClick={() => setDrawer(false)} />}
      <aside className={`sidebar ${drawer ? 'drawer-open' : ''}`} aria-label="Menu principal">
        <div className="side-top"><a href="#dashboard" onClick={() => open('dashboard')} aria-label="VisionQuality AI 360, accueil"><Brand /></a>
          <button type="button" className="mobile-close" aria-label="Fermer la navigation" onClick={() => setDrawer(false)}><X size={20} /></button></div>
        <div className="workspace-chip"><span><Aperture size={16} /></span><div><strong>Espace qualité</strong><small>VisionQuality AI 360</small></div></div>
        <nav>{groups.filter((group) => group.links.length).map((group) => <section key={group.title}>
          <h2>{group.title}</h2>{group.links.map(({ id, title, hint, icon: Icon }) => <a href={`#${id}`} key={id} title={hint} aria-current={page.id === id ? 'page' : undefined}
            className={page.id === id ? 'active' : ''} onClick={() => open(id)}><Icon size={17} strokeWidth={1.7} /><span>{title}</span></a>)}
        </section>)}</nav>
        <div className="sidebar-footer"><div className="side-user"><span className="avatar"><UserRound size={18} /></span>
          <span><strong>{profile.account.username}</strong><small>{profile.account.role ? roleLabel(profile.account.role) : 'Compte humain'}</small></span>
          <button aria-label="Se déconnecter" title="Se déconnecter" onClick={logout}><LogOut size={17} /></button></div></div>
      </aside>
      <div className="workspace"><header className="topbar">
        <div className="breadcrumb"><button className="mobile-menu" aria-label="Ouvrir la navigation" onClick={() => setDrawer(true)}><Menu size={22} /></button>
          <span>Espace qualité</span><small>/</small><strong>{page.title}</strong></div>
        <div className="top-tools"><Badge tone="green"><span className="status-dot" />Session active</Badge>
          <label className="source-select"><span>Source</span><select aria-label="Source des inspections" value={source} onChange={(event) => setSource(event.target.value as Source)}>
            {Object.entries(sourceLabel).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label></div>
      </header><main className="main-content">
        {page.id === 'dashboard' && <Dashboard />}
        {page.id === 'catalogue' && <Catalogue />}
        {page.id === 'inspection' && <ImageInspection />}
        {can('inspections:create') && <LiveInspection hidden={page.id !== 'live'} />}
        {page.id === 'history' && <History />}
        {page.id === 'quality' && <Quality />}
        {page.id === 'predictive' && <PredictiveQuality />}
        {page.id === 'data' && <DataStudio />}
        {page.id === 'ml' && <MLStudio />}
        {can('diagnostics:read') && (page.id === 'assistant' || assistantVisited) && <div hidden={page.id !== 'assistant'}><Assistant /></div>}
        {page.id === 'admin' && <Administration onLogout={logout} />}
      </main></div>
    </div>
  </Workspace>;
}
