import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useSession } from '../components/AuthGate'
import { authMode, logout } from '../services/auth'
import { createProject, deleteProject, listProjects, type Project, type ProjectInput } from '../services/projectsApi'
import { getGisGeographies, type GisGeography } from '../services/gisApi'

const initial = (state = '', district = ''): ProjectInput => ({
  name: '', geography_type: district ? 'district' : 'state', state, district: district || null,
  geography_reference: null, objective: '', target_year: 2030, budget_paise: 0,
})
const money = (paise: number) => `₹${(paise / 100).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`

export default function Workspace({ embedded = false }: { embedded?: boolean }) {
  const { officer } = useSession()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [projects, setProjects] = useState<Project[]>([])
  const [geographies, setGeographies] = useState<GisGeography[]>([])
  const [form, setForm] = useState<ProjectInput>(() => initial(params.get('state') || '', params.get('district') || ''))
  const [budgetRupees, setBudgetRupees] = useState('')
  const [creating, setCreating] = useState(params.get('new') === '1')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [deleteName, setDeleteName] = useState('')
  useEffect(() => { void listProjects().then(setProjects).catch((reason: Error) => setError(reason.message)) }, [])
  useEffect(() => { void getGisGeographies().then((items) => {
    setGeographies(items)
    setForm((current) => {
      const state = items.find((item) => item.name.toLowerCase() === current.state.trim().toLowerCase())
      if (!state) return { ...current, state: '', district: null }
      const district = state.districts.find((item) => item.toLowerCase() === current.district?.trim().toLowerCase())
      return { ...current, state: state.name, district: current.geography_type === 'district' ? district || null : current.district }
    })
  }).catch(() => {}) }, [])
  const districts = geographies.find((item) => item.name.toLowerCase() === form.state.trim().toLowerCase())?.districts || []
  function change<K extends keyof ProjectInput>(key: K, value: ProjectInput[K]) { setForm((previous) => ({ ...previous, [key]: value })) }
  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(''); setBusy(true)
    try {
      if (!/^\d+(\.\d{1,2})?$/.test(budgetRupees)) throw new Error('Enter a valid INR amount with at most two decimal places.')
      const [whole, fraction = ''] = budgetRupees.split('.')
      const paise = BigInt(whole) * 100n + BigInt((fraction + '00').slice(0, 2))
      if (paise > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error('Budget exceeds the supported amount.')
      const project = await createProject({ ...form, budget_paise: Number(paise), district: form.district || null, geography_reference: form.geography_reference || null })
      navigate(`/workspace/projects/${project.id}${['city', 'highway_corridor', 'custom'].includes(project.geography_type) ? '?tab=gis' : ''}`)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not create project.') }
    finally { setBusy(false) }
  }
  async function removeProject(project: Project) {
    if (deleteName !== project.name) return
    setBusy(true); setError('')
    try {
      await deleteProject(project.id)
      setProjects((items) => items.filter((item) => item.id !== project.id))
      setDeletingId(null); setDeleteName('')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not delete project.') }
    finally { setBusy(false) }
  }
  return <main className={`private-page${embedded ? ' embedded-private-page' : ''}`}>{!embedded && <header className="private-header">
    <div><span className="private-eyebrow">EV INFRA MAP INDIA</span><h1>Government Planning Workspace</h1><p>Welcome, {officer?.name}</p>{authMode === 'demo' && <small className="private-demo-indicator">Demo Workspace · Prototype authentication</small>}</div>
    <nav><Link to="/">Public Map</Link>{officer?.role === 'admin' && <Link to="/admin">Administration</Link>}<button onClick={() => void logout()}>Sign Out</button></nav>
  </header>}
  <section className="private-section"><div className="private-section-head"><h2>My Projects</h2><button className="private-primary" onClick={() => setCreating((value) => !value)}>+ New Planning Project</button></div>
    {error && <p role="alert" className="private-error">{error}</p>}
    {creating && <form className="private-form workspace-create-form" onSubmit={(event) => void submit(event)}>
      <h3>New planning project</h3>
      <label>Project Name<input required minLength={3} maxLength={200} value={form.name} onChange={(e) => change('name', e.target.value)} placeholder="Belagavi EV Infrastructure 2030" /></label>
      <label>Geography Type<select value={form.geography_type} onChange={(e) => setForm((current) => ({ ...current, geography_type: e.target.value, district: e.target.value === 'state' ? null : current.district }))}><option value="state">State</option><option value="district">District</option><option value="city">City</option><option value="highway_corridor">Highway Corridor</option><option value="custom">Custom</option></select></label>
      <label>State{geographies.length > 0
        ? <select required value={form.state} onChange={(e) => setForm((current) => ({ ...current, state: e.target.value, district: null }))}><option value="">Choose a state</option>{geographies.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</select>
        : <input required value={form.state} onChange={(e) => change('state', e.target.value)} />}</label>
      {form.geography_type === 'district' ? <label>District{geographies.length > 0
        ? <select required value={form.district || ''} onChange={(e) => change('district', e.target.value)}><option value="">Choose a district</option>{districts.map((item) => <option key={item} value={item}>{item}</option>)}</select>
        : <input required value={form.district || ''} onChange={(e) => change('district', e.target.value)} />}</label>
        : form.geography_type !== 'state' && <label>{form.geography_type === 'city' ? 'City name' : form.geography_type === 'highway_corridor' ? 'Corridor name' : 'Area name'}<input required value={form.district || ''} onChange={(e) => change('district', e.target.value)} /></label>}
      {form.geography_type === 'district' && <p className="private-form-hint">Choose a source-listed district for GIS screening. Newer districts may not yet have a validated source polygon.</p>}
      <label className="workspace-form-wide">Objective<textarea required minLength={3} value={form.objective} onChange={(e) => change('objective', e.target.value)} placeholder="Meet future EV demand" /></label>
      <label>Target Year<input type="number" min="2026" max="2100" required value={form.target_year} onChange={(e) => change('target_year', Number(e.target.value))} /></label>
      <label>Planning Budget (INR)<input inputMode="decimal" required value={budgetRupees} onChange={(e) => setBudgetRupees(e.target.value)} placeholder="50000000" /></label>
      <button className="private-primary" disabled={busy}>Create Project</button>
    </form>}
    {projects.length === 0 && !creating && <p>No projects yet. Create your first planning project.</p>}
    <div className="private-grid">{projects.map((project) => <article className="private-card" key={project.id}>
      <h3>{project.name}</h3><p>{project.district ? `${project.district}, ` : ''}{project.state}</p>
      <p>{money(project.budget_paise)} · Target {project.target_year}{project.status === 'planning' ? '' : ` · ${project.status}`}</p>
      <div className="project-card-actions"><Link to={`/workspace/projects/${project.id}`}>Open Project →</Link>
        {project.access === 'owner' && <button type="button" className="project-delete-trigger" onClick={() => { setDeletingId(project.id); setDeleteName('') }}>Delete project</button>}
      </div>
      {deletingId === project.id && <div className="project-delete-confirm" role="group" aria-label={`Confirm deletion of ${project.name}`}>
        <p>Delete <strong>{project.name}</strong> and its imported datasets? This cannot be undone.</p>
        <label>Type the project name to confirm<input value={deleteName} onChange={(event) => setDeleteName(event.target.value)} autoComplete="off" /></label>
        <div><button type="button" className="project-delete-cancel" onClick={() => { setDeletingId(null); setDeleteName('') }}>Cancel</button>
          <button type="button" className="project-delete-final" disabled={busy || deleteName !== project.name} onClick={() => void removeProject(project)}>{busy ? 'Deleting…' : 'Delete permanently'}</button></div>
      </div>}
    </article>)}</div>
  </section></main>
}
