import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, CalendarDays, Clock3, Database, FileText, LayoutDashboard, MapPin, MapPinned, MoreHorizontal, Settings2, SlidersHorizontal, Target, Wallet } from 'lucide-react'
import { getProject, updateProject, type Project } from '../services/projectsApi'
import { getGisGeographies, type GisGeography } from '../services/gisApi'
import VahanIntelligence from './VahanIntelligence'
import ProjectGis from './ProjectGis'
import PlanningBoundaryEditor from './PlanningBoundaryEditor'
import ProjectSettingsPage from './ProjectSettingsPage'
import ProjectBudget from './ProjectBudget'
import ProjectReport from './ProjectReport'
import ProjectOverviewSummary from './ProjectOverviewSummary'
import './projectDetail.css'

const tabs = ['overview', 'inputs', 'vahan', 'gis', 'budget', 'report', 'settings'] as const
type Tab = typeof tabs[number]

export default function ProjectDetail({ embedded = false }: { embedded?: boolean }) {
  const id = Number(useParams().projectId)
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const [project, setProject] = useState<Project | null>(null)
  const [geographies, setGeographies] = useState<GisGeography[]>([])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [editingBoundary, setEditingBoundary] = useState(false)
  const [budget, setBudget] = useState('')

  useEffect(() => {
    setEditingBoundary(false)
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

  const requestedTab = location.pathname.endsWith('/settings') ? 'settings' : searchParams.get('tab')
  const activeTab: Tab = tabs.find((item) => item === requestedTab) || 'overview'
  function selectTab(tab: Tab) {
    navigate(`/workspace/projects/${id}${tab === 'settings' ? '/settings' : tab === 'overview' ? '' : `?tab=${tab}`}`)
    document.querySelector('.workspace')?.scrollTo({ top: 0, behavior: 'smooth' })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const edit = project?.access === 'owner' || project?.access === 'editor'
  const needsDrawnBoundary = project?.geography_type === 'city' || project?.geography_type === 'highway_corridor' || project?.geography_type === 'custom'
  const gisEligible = project?.geography_type === 'district' || project?.geography_type === 'state' || (needsDrawnBoundary && Boolean(project?.planning_boundary_geojson))
  const districts = geographies.find((item) => item.name.toLowerCase() === project?.state.trim().toLowerCase())?.districts || []
  const money = project ? `₹${(project.budget_paise / 100).toLocaleString('en-IN')}` : ''
  const geography = project ? `${project.district ? `${project.district}, ` : ''}${project.state}` : ''

  return <main className={`private-page project-detail-page${embedded ? ' embedded-private-page' : ''}`}>
    {!embedded && <header className="private-header"><div><span className="private-eyebrow">EV INFRA MAP INDIA</span><h1>{project?.name || 'Planning Project'}</h1><p>Private government planning workspace</p></div><nav><Link to="/workspace">← My Projects</Link><Link to="/">Public Map</Link></nav></header>}
    {error && <p role="alert" className="private-error">{error}</p>}
    {!project && !error && <p>Loading project…</p>}
    {project && <>
      <header className="project-page-intro"><div className="project-page-title"><Link className="project-page-back" to="/workspace" aria-label="Back to all projects" title="All projects"><ArrowLeft size={18} aria-hidden="true" /></Link><div><h2>{project.name}</h2><p>{geography} <span aria-hidden="true">·</span> Target {project.target_year}</p></div></div>
        <details className="project-page-menu"><summary aria-label="Project menu" title="Project menu"><MoreHorizontal size={20} aria-hidden="true" /></summary><div><Link to={activeTab === 'settings' ? `/workspace/projects/${id}` : `/workspace/projects/${id}/settings`}><Settings2 size={16} aria-hidden="true" />{activeTab === 'settings' ? 'Back to project' : 'Project settings'}</Link></div></details></header>
      {activeTab !== 'settings' && <nav className="project-tabs" aria-label="Project sections">
        {([['overview', 'Overview', LayoutDashboard], ['inputs', 'Planning inputs', SlidersHorizontal], ['vahan', 'VAHAN data', Database], ['gis', 'GIS analysis', MapPinned], ['budget', 'Budget planning', Wallet], ['report', 'Report', FileText]] as const).map(([key, label, Icon]) =>
          <button key={key} type="button" className={activeTab === key ? 'active' : ''} aria-current={activeTab === key ? 'page' : undefined} onClick={() => selectTab(key)}><Icon size={16} aria-hidden="true" />{label}</button>)}
      </nav>}

      {activeTab === 'overview' && <section className="private-section project-home" aria-labelledby="project-overview-title">
        <div className="project-home-heading"><h2 id="project-overview-title">Project overview</h2><button type="button" className="private-primary" onClick={() => selectTab('inputs')}>Edit planning inputs</button></div>
        <div className="project-facts">
          <div><span className="project-fact-icon location"><MapPin size={20} aria-hidden="true" /></span><span>Project area</span><strong>{geography}</strong><small>{project.geography_type}</small></div>
          <div><span className="project-fact-icon budget"><Wallet size={20} aria-hidden="true" /></span><span>Planning budget</span><strong>{money}</strong><small>INR estimate</small></div>
          <div><span className="project-fact-icon year"><CalendarDays size={20} aria-hidden="true" /></span><span>Target year</span><strong>{project.target_year}</strong><small>Planning horizon</small></div>
        </div>
        <div className="project-home-objective"><span className="project-fact-icon objective"><Target size={19} aria-hidden="true" /></span><div><strong>Objective</strong><p>{project.objective || 'No objective recorded yet.'}</p></div></div>
        <ProjectOverviewSummary projectId={id} projectStatus={project.status} onGo={selectTab} />
        <p className="project-home-updated"><Clock3 size={14} aria-hidden="true" /> Last saved {new Date(project.updated_at).toLocaleString('en-IN')}</p>
      </section>}

      {activeTab === 'inputs' && <section className="private-section project-settings"><div className="project-section-heading"><h2>Planning inputs</h2></div><form className="private-form project-input-form" onSubmit={(event) => void save(event)}>
        <div className="project-form-group"><div className="project-form-group-head"><span><SlidersHorizontal size={18} aria-hidden="true" /></span><h3>Project basics</h3></div><div className="project-form-grid">
          <label>Project name<input disabled={!edit} required value={project.name} onChange={(e) => setProject({ ...project, name: e.target.value })} /></label>
          <label>Status<select disabled={!edit} value={project.status} onChange={(e) => setProject({ ...project, status: e.target.value })}><option value="draft">Draft</option><option value="planning">Planning</option><option value="archived">Archived</option></select></label>
        </div></div>
        <div className="project-form-group"><div className="project-form-group-head"><span><MapPin size={18} aria-hidden="true" /></span><h3>Geography</h3></div><div className="project-form-grid">
          <label>Geography type<select disabled={!edit} value={project.geography_type} onChange={(e) => setProject({ ...project, geography_type: e.target.value })}><option value="state">State</option><option value="district">District</option><option value="city">City</option><option value="highway_corridor">Highway Corridor</option><option value="custom">Custom</option></select></label>
          <label>State<input disabled={!edit} list="project-gis-states" value={project.state} onChange={(e) => setProject({ ...project, state: e.target.value })} /></label>
          <datalist id="project-gis-states">{geographies.map((item) => <option key={item.name} value={item.name} />)}</datalist>
          <label>District / region<input disabled={!edit} list="project-gis-districts" value={project.district || ''} onChange={(e) => setProject({ ...project, district: e.target.value || null })} /></label>
          <datalist id="project-gis-districts">{districts.map((item) => <option key={item} value={item} />)}</datalist>
          {project.geography_type === 'district' && <p className="private-form-hint">Choose a district from the source list for GIS screening.</p>}
        </div></div>
        <div className="project-form-group"><div className="project-form-group-head"><span><Target size={18} aria-hidden="true" /></span><h3>Planning goals</h3></div><div className="project-form-grid">
          <label>Target year<input disabled={!edit} type="number" min="2026" max="2100" value={project.target_year} onChange={(e) => setProject({ ...project, target_year: Number(e.target.value) })} /></label>
          <label>Planning budget (INR)<input disabled={!edit} inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
          <label className="project-form-wide">Objective<textarea disabled={!edit} value={project.objective} onChange={(e) => setProject({ ...project, objective: e.target.value })} /></label>
        </div></div>
        {edit && <div className="project-form-actions"><button className="private-primary" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</button>{saved && <span role="status">Changes saved</span>}</div>}
      </form></section>}

      {activeTab === 'settings' && <ProjectSettingsPage project={project} onSaved={setProject} canEdit={Boolean(edit)}
        onGo={selectTab} onEditBoundary={() => { setEditingBoundary(true); selectTab('gis') }} />}
      {activeTab === 'vahan' && <VahanIntelligence projectId={id} canEdit={Boolean(edit)} />}
      {activeTab === 'budget' && <ProjectBudget projectId={id} canEdit={Boolean(edit)} onGoToGis={() => selectTab('gis')} />}
      {activeTab === 'report' && <ProjectReport projectId={id} canEdit={Boolean(edit)} onGo={selectTab} />}
      {activeTab === 'gis' && needsDrawnBoundary && (editingBoundary || !project.planning_boundary_geojson)
        ? edit ? <PlanningBoundaryEditor project={project} onSaved={(updated) => { setProject(updated); setEditingBoundary(false) }}
          onCancel={project.planning_boundary_geojson ? () => setEditingBoundary(false) : undefined} />
          : <section className="private-section"><h2>Planning area unavailable</h2><p>An editor must draw and save this project's boundary before GIS analysis can run.</p></section>
        : activeTab === 'gis' && gisEligible ? <>
          {needsDrawnBoundary && edit && <div className="project-boundary-edit"><button type="button" onClick={() => setEditingBoundary(true)}>Edit planning area</button></div>}
          <ProjectGis projectId={id} canEdit={Boolean(edit)} budgetInr={project.budget_paise / 100} preferences={project.settings} />
        </> : activeTab === 'gis' && <section className="private-section"><h2>GIS analysis</h2><p>This project needs a planning boundary before analysis can run.</p></section>}
    </>}
  </main>
}
