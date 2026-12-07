import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { getProject, updateProject, type Project } from '../services/projectsApi'
import { getGisGeographies, type GisGeography } from '../services/gisApi'
import VahanIntelligence from './VahanIntelligence'
import ProjectGis from './ProjectGis'
import './projectDetail.css'

const tabs = ['overview', 'settings', 'vahan', 'gis'] as const
type Tab = typeof tabs[number]

export default function ProjectDetail({ embedded = false }: { embedded?: boolean }) {
  const id = Number(useParams().projectId)
  const [searchParams, setSearchParams] = useSearchParams()
  const [project, setProject] = useState<Project | null>(null)
  const [geographies, setGeographies] = useState<GisGeography[]>([])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [budget, setBudget] = useState('')

  useEffect(() => {
    if (!Number.isInteger(id) || id < 1) { setError('Project not found.'); return }
    void getProject(id).then((result) => {
      setProject(result)
      setBudget(String(result.budget_paise / 100))
    }).catch((reason: Error) => setError(reason.message))
  }, [id])
  useEffect(() => { void getGisGeographies().then(setGeographies).catch(() => {}) }, [])

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!project) return
    setError(''); setSaved(false); setSaving(true)
    try {
      if (!/^\d+(\.\d{1,2})?$/.test(budget)) throw new Error('Enter a valid INR amount.')
      const [whole, fraction = ''] = budget.split('.')
      const paise = BigInt(whole) * 100n + BigInt((fraction + '00').slice(0, 2))
      if (paise > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error('Budget exceeds the supported amount.')
      const result = await updateProject(id, {
        revision: project.revision, name: project.name, geography_type: project.geography_type,
        state: project.state, district: project.district, geography_reference: project.geography_reference,
        objective: project.objective, target_year: project.target_year, budget_paise: Number(paise), status: project.status,
      })
      setProject(result)
      setSaved(true)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Save failed.') }
    finally { setSaving(false) }
  }

  const requestedTab = searchParams.get('tab')
  const activeTab: Tab = tabs.find((item) => item === requestedTab) || 'overview'
  function selectTab(tab: Tab) {
    setSearchParams((current) => {
      const next = new URLSearchParams(current)
      if (tab === 'overview') next.delete('tab')
      else next.set('tab', tab)
      return next
    })
    document.querySelector('.workspace')?.scrollTo({ top: 0, behavior: 'smooth' })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const edit = project?.access === 'owner' || project?.access === 'editor'
  const gisEligible = project?.geography_type === 'district' || project?.geography_type === 'state'
  const districts = geographies.find((item) => item.name.toLowerCase() === project?.state.trim().toLowerCase())?.districts || []
  const money = project ? `₹${(project.budget_paise / 100).toLocaleString('en-IN')}` : ''
  const geography = project ? `${project.district ? `${project.district}, ` : ''}${project.state}` : ''

  return <main className={`private-page project-detail-page${embedded ? ' embedded-private-page' : ''}`}>
    {!embedded && <header className="private-header"><div><span className="private-eyebrow">EV INFRA MAP INDIA</span><h1>{project?.name || 'Planning Project'}</h1><p>Private government planning workspace</p></div><nav><Link to="/workspace">← My Projects</Link><Link to="/">Public Map</Link></nav></header>}
    {error && <p role="alert" className="private-error">{error}</p>}
    {!project && !error && <p>Loading project…</p>}
    {project && <>
      <div className="project-page-topline"><Link to="/workspace">← All projects</Link></div>
      <header className="project-page-intro"><div><h2>{project.name}</h2><p>{geography} <span aria-hidden="true">·</span> Target {project.target_year}</p></div></header>
      <nav className="project-tabs" aria-label="Project sections">
        {([['overview', 'Overview'], ['settings', 'Planning inputs'], ['vahan', 'VAHAN data'], ['gis', 'GIS analysis']] as [Tab, string][]).map(([key, label]) =>
          <button key={key} type="button" className={activeTab === key ? 'active' : ''} aria-current={activeTab === key ? 'page' : undefined} onClick={() => selectTab(key)}>{label}</button>)}
      </nav>

      {activeTab === 'overview' && <section className="private-section project-home" aria-labelledby="project-overview-title">
        <div className="project-home-heading"><h2 id="project-overview-title">Project overview</h2><button type="button" className="private-primary" onClick={() => selectTab('settings')}>Edit planning inputs</button></div>
        <div className="project-facts"><div><span>Geography</span><strong>{geography}</strong><small>{project.geography_type}</small></div><div><span>Planning budget</span><strong>{money}</strong><small>Target {project.target_year}</small></div></div>
        <div className="project-home-objective"><span>Objective</span><p>{project.objective || 'No objective recorded yet.'}</p></div>
        <div className="project-home-actions"><button type="button" onClick={() => selectTab('vahan')}><strong>VAHAN data</strong><span>Review registration trends and import an aggregate dataset.</span><b>Open data →</b></button><button type="button" onClick={() => selectTab('gis')}><strong>GIS analysis</strong><span>View the boundary, coverage gaps and candidate sites.</span><b>Open analysis →</b></button></div>
        <p className="project-home-updated">Last saved {new Date(project.updated_at).toLocaleString('en-IN')}</p>
      </section>}

      {activeTab === 'settings' && <section className="private-section project-settings"><div className="project-section-heading"><h2>Planning inputs</h2></div><form className="private-form project-input-form" onSubmit={(event) => void save(event)}>
        <label>Project Name<input disabled={!edit} required value={project.name} onChange={(e) => setProject({ ...project, name: e.target.value })} /></label>
        <label>Geography Type<select disabled={!edit} value={project.geography_type} onChange={(e) => setProject({ ...project, geography_type: e.target.value })}><option value="state">State</option><option value="district">District</option><option value="city">City</option><option value="highway_corridor">Highway Corridor</option><option value="custom">Custom</option></select></label>
        <label>State<input disabled={!edit} list="project-gis-states" value={project.state} onChange={(e) => setProject({ ...project, state: e.target.value })} /></label>
        <datalist id="project-gis-states">{geographies.map((item) => <option key={item.name} value={item.name} />)}</datalist>
        <label>District / Region<input disabled={!edit} list="project-gis-districts" value={project.district || ''} onChange={(e) => setProject({ ...project, district: e.target.value || null })} /></label>
        <datalist id="project-gis-districts">{districts.map((item) => <option key={item} value={item} />)}</datalist>
        {project.geography_type === 'district' && <p className="private-form-hint">Select a district from the source list for GIS screening. Newly created districts may need newer boundary data.</p>}
        <label className="project-form-wide">Objective<textarea disabled={!edit} value={project.objective} onChange={(e) => setProject({ ...project, objective: e.target.value })} /></label>
        <label>Target Year<input disabled={!edit} type="number" min="2026" max="2100" value={project.target_year} onChange={(e) => setProject({ ...project, target_year: Number(e.target.value) })} /></label>
        <label>Planning Budget (INR)<input disabled={!edit} inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
        <label>Status<select disabled={!edit} value={project.status} onChange={(e) => setProject({ ...project, status: e.target.value })}><option value="draft">Draft</option><option value="planning">Planning</option><option value="archived">Archived</option></select></label>
        {edit && <div className="project-form-actions"><button className="private-primary" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</button>{saved && <span role="status">Changes saved</span>}</div>}
      </form></section>}

      {activeTab === 'vahan' && <VahanIntelligence projectId={id} canEdit={Boolean(edit)} />}
      {activeTab === 'gis' && (gisEligible ? <ProjectGis projectId={id} canEdit={Boolean(edit)} budgetInr={project.budget_paise / 100} /> : <section className="private-section"><h2>GIS analysis</h2><p>GIS screening supports state and district projects with a source polygon. This project needs a validated boundary before analysis can run.</p></section>)}
    </>}
  </main>
}
