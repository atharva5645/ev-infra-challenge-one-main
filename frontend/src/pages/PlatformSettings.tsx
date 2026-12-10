import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ArrowRight, BookOpen, Database, LogIn, LogOut, ShieldCheck, Workflow } from 'lucide-react'
import { useSession } from '../components/AuthGate'
import MethodologyData from '../components/MethodologyData'
import { authMode, logout } from '../services/auth'
import { roadmap, sources } from '../data/platformInfo'
import './platformSettings.css'

const loginDestination = `/login?next=${encodeURIComponent('/?section=Settings')}`
const settingsSections = [
  { id: 'account', label: 'Account', icon: ShieldCheck },
  { id: 'sources', label: 'Data sources', icon: Database },
  { id: 'methodology', label: 'Methodology', icon: Workflow },
  { id: 'architecture', label: 'Architecture', icon: BookOpen },
] as const

export default function PlatformSettings() {
  const location = useLocation()
  const { user, officer, loading, profileError, refresh } = useSession()
  const [signingOut, setSigningOut] = useState(false)
  const [error, setError] = useState('')
  const requestedPanel = new URLSearchParams(location.search).get('panel') || location.hash.slice(1).replace(/^platform-/, '')
  const activeSection = settingsSections.find(({ id }) => id === requestedPanel)?.id
    || (new URLSearchParams(location.search).get('section') === 'Methodology & Data' ? 'methodology' : 'account')

  async function signOut() {
    setSigningOut(true)
    setError('')
    try { await logout() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not sign out.') }
    finally { setSigningOut(false) }
  }

  return <div className="platform-settings-page">
    <nav className="platform-settings-jump" aria-label="Settings sections">{settingsSections.map(({ id, label, icon: Icon }) => <Link key={id} to={`/?section=Settings&panel=${id}`} className={activeSection === id ? 'active' : ''} aria-current={activeSection === id ? 'page' : undefined}><Icon size={16} aria-hidden="true" />{label}</Link>)}</nav>

    {activeSection === 'account' && <section className="platform-settings-card platform-account-card" id="account" aria-labelledby="platform-account-title">
      <div className="platform-settings-card-head"><span className="platform-settings-icon"><ShieldCheck size={21} /></span><div><h3 id="platform-account-title">Account</h3><p>{loading ? 'Checking your session…' : user ? 'Signed in to the planning workspace' : 'Sign in to access private planning projects'}</p></div></div>
      {error && <p role="alert" className="private-error">{error}</p>}
      {loading ? <p className="platform-settings-muted">Checking account status…</p> : user ? <div className="platform-account-details"><div><span>Name</span><strong>{officer?.name || user.email || 'Officer'}</strong></div><div><span>Email</span><strong>{officer?.email || user.email || 'Unavailable'}</strong></div><div><span>Access</span><strong>{officer ? `${officer.role.replace(/_/g, ' ')} · ${officer.approval_status}` : 'Profile unavailable'}</strong></div><div><span>Sign-in mode</span><strong>{authMode === 'demo' ? 'Demo workspace' : 'Firebase authentication'}</strong></div></div> : null}
      {user && !officer && profileError && <p role="alert" className="private-error">{profileError}</p>}
      <div className="platform-settings-actions">{user ? <><Link className="platform-settings-primary" to="/workspace">Open officer workspace <ArrowRight size={16} /></Link>{!officer && <button type="button" onClick={() => void refresh()}>Retry profile</button>}<button type="button" onClick={() => void signOut()} disabled={signingOut}><LogOut size={16} />{signingOut ? 'Signing out…' : 'Sign out'}</button></> : <Link className="platform-settings-primary" to={loginDestination}><LogIn size={16} /> Sign in</Link>}</div>
    </section>}

    {activeSection === 'sources' && <section className="platform-settings-card" id="sources" aria-labelledby="platform-sources-title">
      <div className="platform-settings-card-head"><span className="platform-settings-icon"><Database size={21} /></span><div><h3 id="platform-sources-title">Data sources and limitations</h3><p>What the application loads, where it comes from, and what remains unavailable.</p></div></div>
      <div className="platform-source-grid">{sources.map(([name, status, purpose, fields, coverage, note, reference]) => <article className="platform-source-card" key={name}>
        <div><h4>{name}</h4><span className={status.includes('Prospective') ? 'future' : ''}>{status}</span></div>
        <p>{purpose}</p>
        <dl><div><dt>Available data</dt><dd>{fields}</dd></div><div><dt>Coverage</dt><dd>{coverage}</dd></div></dl>
        <small>{note}</small>{reference && <a href={reference} target="_blank" rel="noreferrer">Source reference <ArrowRight size={13} /></a>}
      </article>)}</div>
      <p className="platform-settings-note">Integrated means retrieved or rendered in the current application. A named underlying publisher does not imply a direct connection. Prospective sources have no loaded records.</p>
    </section>}

    {activeSection === 'methodology' && <section className="platform-settings-card platform-methodology-card" id="methodology" aria-labelledby="platform-methodology-title">
      <div className="platform-settings-card-head"><span className="platform-settings-icon"><Workflow size={21} /></span><div><h3 id="platform-methodology-title">Methodology &amp; data pipeline</h3><p>How the public platform processes source records. Expand a stage to review its assumptions and limits; officer GIS and budget methods are documented in each project.</p></div></div>
      <MethodologyData embedded />
    </section>}

    {activeSection === 'architecture' && <section className="platform-settings-card" id="architecture" aria-labelledby="platform-architecture-title">
      <div className="platform-settings-card-head"><span className="platform-settings-icon"><BookOpen size={21} /></span><div><h3 id="platform-architecture-title">Architecture and scale-up roadmap</h3><p>Current prototype path and the original longer-term deployment plan.</p></div></div>
      <div className="platform-architecture"><div><span>Current path</span><p>Directory and map sources <ArrowRight size={15} /> FastAPI validation and planning <ArrowRight size={15} /> React GIS</p></div><div><span>Proposed target</span><p>Governed data providers <ArrowRight size={15} /> Versioned ingestion <ArrowRight size={15} /> PostgreSQL / PostGIS <ArrowRight size={15} /> Analytics and GIS</p></div></div>
      <details className="platform-roadmap"><summary>View original scale-up roadmap</summary><p className="platform-settings-note">These are original prototype planning milestones, not the current project release phases or a claim that every item is complete.</p><div className="platform-roadmap-grid">{roadmap.map(([phase, title, objective, dependencies, work, criteria]) => <article key={phase}><span>{phase}</span><h4>{title}</h4><p><strong>Objective:</strong> {objective}</p><p><strong>Data:</strong> {dependencies}</p><p><strong>Work:</strong> {work}</p><p><strong>Completion:</strong> {criteria}</p></article>)}</div></details>
      <p className="platform-settings-note">Production use still needs verified source rights, operational monitoring, backup procedures, and site-level power and land checks. The project uses a local database today; PostgreSQL/PostGIS is a proposed future deployment.</p>
    </section>}
  </div>
}
