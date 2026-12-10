import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Database, MapPinned, Settings2, ShieldCheck, Trash2, ArrowUpRight, CircleHelp, SlidersHorizontal } from 'lucide-react'
import { changeProjectMemberRole, deleteProject, inviteProjectMember, listProjectMembers, revokeProjectMember,
  updateProject, updateProjectSettings, type Project, type ProjectMember, type ProjectSettings } from '../services/projectsApi'
import { getGisAnalysis, getGisSourceStatus, type GisAnalysis, type GisSourceStatus } from '../services/gisApi'
import { listVahanDatasets, selectVahanDataset, type VahanDataset } from '../services/vahanApi'
import './projectSettingsPage.css'

const layerLabels: Record<keyof ProjectSettings['map']['layers'], string> = {
  boundary: 'Project boundary', districts: 'District outlines', chargers: 'Chargers in area',
  borderChargers: 'Chargers across border', gaps: 'Coverage gap cells', roads: 'Major roads',
  candidates: 'Candidate sites', pois: 'Activity places',
}
const gapLabels: Record<string, string> = { charger_scarcity: 'Charger scarcity', charger_distance: 'Distance to charger', road_access: 'Road access', activity_demand: 'Activity and demand' }
const siteLabels: Record<string, string> = { demand_proxy: 'Regional demand', coverage_gap: 'Coverage gap', road_access: 'Road access', activity_center: 'Nearby activity', infrastructure_separation: 'Charger separation' }
const balancedGap = { charger_scarcity: .40, charger_distance: .25, road_access: .20, activity_demand: .15 }
const balancedSite = { demand_proxy: .30, coverage_gap: .25, road_access: .20, activity_center: .15, infrastructure_separation: .10 }
const budgetLabels: Record<keyof ProjectSettings['budget_weights'], string> = { suitability: 'Site suitability', gap: 'Coverage gap', demand: 'Demand proxy', road: 'Road access' }
const pct = (weights: Record<string, number>) => Math.round(Object.values(weights).reduce((sum, value) => sum + value, 0) * 100)

export default function ProjectSettingsPage({ project, onSaved, canEdit, onGo, onEditBoundary }: {
  project: Project; onSaved: (project: Project) => void; canEdit: boolean
  onGo: (tab: 'inputs' | 'vahan' | 'gis') => void; onEditBoundary: () => void
}) {
  const navigate = useNavigate()
  const [settings, setSettings] = useState<ProjectSettings>(project.settings)
  const [name, setName] = useState(project.name)
  const [source, setSource] = useState<GisSourceStatus | null>(null)
  const [analysis, setAnalysis] = useState<GisAnalysis | null>(null)
  const [datasets, setDatasets] = useState<VahanDataset[]>([])
  const [members, setMembers] = useState<ProjectMember[]>([])
  const [memberEmail, setMemberEmail] = useState('')
  const [memberRole, setMemberRole] = useState<'viewer' | 'editor'>('viewer')
  const [revokingId, setRevokingId] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [deleteName, setDeleteName] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => { setSettings(project.settings); setName(project.name) }, [project.id, project.settings, project.name])
  useEffect(() => {
    void Promise.allSettled([getGisSourceStatus(project.id), getGisAnalysis(project.id), listVahanDatasets(project.id)])
      .then(([status, latest, versions]) => {
        if (status.status === 'fulfilled') setSource(status.value)
        if (latest.status === 'fulfilled') setAnalysis(latest.value)
        if (versions.status === 'fulfilled') setDatasets(versions.value)
      })
  }, [project.id])
  useEffect(() => { if (project.access === 'owner') void listProjectMembers(project.id).then(setMembers).catch(() => {}) }, [project.id, project.access])

  function updateMap(value: Partial<ProjectSettings['map']>) {
    setSettings((current) => ({ ...current, map: { ...current.map, ...value } }))
    setMessage('')
  }
  function updateWeight(group: 'gap_weights' | 'site_weights', key: string, percent: number) {
    setSettings((current) => ({ ...current, analysis: { ...current.analysis,
      [group]: { ...current.analysis[group], [key]: Math.max(0, Math.min(100, percent)) / 100 } } }))
    setMessage('')
  }
  async function saveSettings() {
    if (!canEdit) return
    if (pct(settings.analysis.gap_weights) !== 100 || pct(settings.analysis.site_weights) !== 100 || pct(settings.budget_weights) !== 100) {
      setError('Each scoring group must total 100%.'); return
    }
    setBusy(true); setError(''); setMessage('')
    try {
      const updated = await updateProjectSettings(project.id, project.revision, settings)
      onSaved(updated); setMessage('Settings saved. GIS weights apply to the next analysis; portfolio weights apply to the next optimization.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not save settings.') }
    finally { setBusy(false) }
  }
  async function saveProject(changes: { name?: string; status?: string }, success: string) {
    setBusy(true); setError(''); setMessage('')
    try {
      const updated = await updateProject(project.id, { revision: project.revision, ...changes })
      onSaved(updated); setMessage(success)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not update project.') }
    finally { setBusy(false) }
  }
  async function chooseDataset(datasetId: string) {
    setBusy(true); setError(''); setMessage('')
    try {
      await selectVahanDataset(project.id, datasetId)
      setDatasets(await listVahanDatasets(project.id))
      setMessage('VAHAN dataset selected. Run a new GIS analysis to use it.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not select dataset.') }
    finally { setBusy(false) }
  }
  async function removeProject() {
    if (deleteName !== project.name || project.access !== 'owner') return
    setBusy(true); setError('')
    try { await deleteProject(project.id); navigate('/workspace') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not delete project.'); setBusy(false) }
  }
  async function inviteMember() {
    setBusy(true); setError(''); setMessage('')
    try { const added = await inviteProjectMember(project.id, memberEmail.trim(), memberRole)
      setMembers((current) => [...current, added]); setMemberEmail(''); setMessage(`${added.name} can now access this project.`) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not add officer.') }
    finally { setBusy(false) }
  }
  async function changeRole(member: ProjectMember, role: 'viewer' | 'editor') {
    setBusy(true); setError('')
    try { const updated = await changeProjectMemberRole(project.id, member.officer_id, role)
      setMembers((current) => current.map((item) => item.officer_id === updated.officer_id ? updated : item)) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not change access.') }
    finally { setBusy(false) }
  }
  async function revokeMember(officerId: number) {
    setBusy(true); setError('')
    try { await revokeProjectMember(project.id, officerId)
      setMembers((current) => current.filter((item) => item.officer_id !== officerId)); setRevokingId(null); setMessage('Project access removed.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not remove access.') }
    finally { setBusy(false) }
  }

  const drawnArea = ['city', 'highway_corridor', 'custom'].includes(project.geography_type)
  const settingsChanged = JSON.stringify(settings) !== JSON.stringify(project.settings)
  return <div className="project-settings-page">
    <header className="project-settings-intro"><div><span>PROJECT / SETTINGS</span><h2>Project settings</h2><p>Manage map preferences, analysis defaults and project access.</p></div>
      {canEdit && <div className="project-settings-save"><span aria-live="polite">{settingsChanged ? 'Unsaved changes' : 'All changes saved'}</span><button type="button" className="private-primary" disabled={busy || !settingsChanged} onClick={() => void saveSettings()}>{busy ? 'Saving…' : 'Save changes'}</button></div>}</header>
    {error && <p className="private-error" role="alert">{error}</p>}{message && <p className="project-settings-success" role="status">{message}</p>}
    <div className="project-settings-layout"><nav className="project-settings-jump" aria-label="Settings sections"><span className="project-settings-jump-title">SETTINGS</span><a href="#map-preferences"><MapPinned size={16} />Map preferences</a><a href="#analysis-settings"><SlidersHorizontal size={16} />Analysis</a><a href="#data-sources"><Database size={16} />Data & sources</a><a href="#project-area"><MapPinned size={16} />Project area</a><a href="#project-management"><ShieldCheck size={16} />Management</a></nav><div className="project-settings-content">

    <section className="private-section project-settings-card" id="map-preferences"><div className="project-settings-card-head"><MapPinned size={20} /><div><h3>Map preferences</h3><p>Choose how the map opens. You can change the view anytime on the map.</p></div></div>
      <div className="project-settings-grid"><div className="project-settings-choice"><span>Default view</span><div role="group" aria-label="Default map view"><button type="button" disabled={!canEdit} aria-pressed={settings.map.view_mode === '2d'} onClick={() => updateMap({ view_mode: '2d' })}>2D map</button><button type="button" disabled={!canEdit} aria-pressed={settings.map.view_mode === '3d'} onClick={() => updateMap({ view_mode: '3d' })}>3D map</button></div></div>
        <div className="project-settings-choice"><span>Background</span><div role="group" aria-label="Default map background"><button type="button" disabled={!canEdit} aria-pressed={settings.map.basemap === 'street'} onClick={() => updateMap({ basemap: 'street' })}>Street</button><button type="button" disabled={!canEdit} aria-pressed={settings.map.basemap === 'satellite'} onClick={() => updateMap({ basemap: 'satellite' })}>Satellite</button></div></div>
        <label>Open map at<select disabled={!canEdit} value={settings.map.focus} onChange={(event) => updateMap({ focus: event.target.value as 'project' | 'sites' })}><option value="project">Project area</option><option value="sites">Candidate sites, when available</option></select></label></div>
      <div className="project-settings-subhead">Visible layers by default</div><div className="project-settings-layer-grid">{(Object.keys(layerLabels) as (keyof typeof layerLabels)[]).map((key) => <label key={key}><input type="checkbox" disabled={!canEdit} checked={settings.map.layers[key]} onChange={(event) => updateMap({ layers: { ...settings.map.layers, [key]: event.target.checked } })} />{layerLabels[key]}</label>)}</div>
    </section>

    <section className="private-section project-settings-card" id="analysis-settings"><div className="project-settings-card-head"><Settings2 size={20} /><div><h3>Analysis settings</h3><p>GIS defaults apply to the next analysis. Portfolio weights apply to the next optimization.</p></div></div>
      <div className="project-settings-grid"><label>H3 resolution<select disabled={!canEdit || project.geography_type === 'state'} value={settings.analysis.resolution} onChange={(event) => setSettings((current) => ({ ...current, analysis: { ...current.analysis, resolution: Number(event.target.value) as 5 | 6 | 7 } }))}><option value={5}>5 · broader cells</option>{project.geography_type !== 'state' && <><option value={6}>6 · standard</option><option value={7}>7 · finer cells</option></>}</select></label></div>
      <p className="project-settings-note project-settings-rule"><CircleHelp size={16} />Charger proximity: 10 km · Border context: 25 km. Distances are straight-line screening estimates.</p>
      <details className="project-settings-advanced"><summary>Scoring weights</summary><p>Each group must total 100%. Change these only when you need a documented planning scenario.</p>
        <div className="project-settings-weight-groups">{([['gap_weights', 'Coverage gap score', gapLabels], ['site_weights', 'Candidate suitability', siteLabels]] as const).map(([group, title, labels]) => <div key={group}><div className="project-settings-weight-title"><h4>{title}</h4><span className={pct(settings.analysis[group]) === 100 ? '' : 'invalid'}>{pct(settings.analysis[group])}% total</span></div>
          {Object.entries(labels).map(([key, label]) => <label key={key}>{label}<span><input type="number" min={0} max={100} step={1} disabled={!canEdit} value={Math.round(settings.analysis[group][key] * 100)} onChange={(event) => updateWeight(group, key, Number(event.target.value))} />%</span></label>)}</div>)}</div>
        {canEdit && <button type="button" className="project-settings-reset" onClick={() => setSettings((current) => ({ ...current, analysis: { ...current.analysis, gap_weights: balancedGap, site_weights: balancedSite } }))}>Restore balanced weights</button>}
      </details>
      <details className="project-settings-advanced"><summary>Portfolio benefit weights</summary><p>Used only when optimizing a budget scenario. Existing GIS suitability scores stay unchanged.</p>
        <div className="project-settings-weight-groups"><div><div className="project-settings-weight-title"><h4>Planning benefit</h4><span className={pct(settings.budget_weights) === 100 ? '' : 'invalid'}>{pct(settings.budget_weights)}% total</span></div>
          {(Object.keys(budgetLabels) as (keyof ProjectSettings['budget_weights'])[]).map((key) => <label key={key}>{budgetLabels[key]}<span><input type="number" min={0} max={100} step={1} disabled={!canEdit} value={Math.round(settings.budget_weights[key] * 100)} onChange={(event) => setSettings((current) => ({ ...current, budget_weights: { ...current.budget_weights, [key]: Math.max(0, Math.min(100, Number(event.target.value))) / 100 } }))} />%</span></label>)}</div></div>
      </details>
    </section>

    <section className="private-section project-settings-card" id="data-sources"><div className="project-settings-card-head"><Database size={20} /><div><h3>Data & sources</h3><p>See the inputs behind this project's map and select a registration dataset.</p></div></div>
      <div className="project-settings-source-grid"><div><span>Boundary</span><strong>{source?.boundary.name || (project.planning_boundary_geojson ? 'Officer-defined area' : 'Not yet available')}</strong><small>{source?.boundary.status === 'officer_defined_not_field_surveyed' ? 'Officer-defined · field verification needed' : source?.boundary.status || 'Draw or select an area to begin'}</small></div>
        <div><span>Charger directory</span><strong>{source ? `${source.known_chargers.count} records in area` : 'Awaiting area'}</strong><small>Snapshot: {source?.known_chargers.snapshot_date || '26 Oct 2025'} · operation unverified</small></div>
        <div><span>OpenStreetMap places</span><strong>{source ? `${source.osm_pois.feature_count} features` : 'Awaiting analysis'}</strong><small>{source?.osm_pois.status || 'Unavailable'} · {source?.osm_pois.retrieved_at ? new Date(source.osm_pois.retrieved_at).toLocaleDateString('en-IN') : 'No refresh recorded'}</small></div>
        <div><span>Candidate screening</span><strong>{source ? `${source.candidates.count} sites` : 'Awaiting analysis'}</strong><small>{source?.candidates.status || 'Not run'}</small></div></div>
      <div className="project-settings-dataset"><label>Active VAHAN registration dataset<select disabled={!canEdit || !datasets.length || busy} value={datasets.find((item) => item.active)?.dataset_id || ''} onChange={(event) => void chooseDataset(event.target.value)}><option value="" disabled={datasets.length > 0}>{datasets.length ? 'None selected' : 'No datasets imported'}</option>{datasets.map((item) => <option key={item.dataset_id} value={item.dataset_id}>{item.source_name} · version {item.version_number}{item.source_type === 'synthetic' ? ' · demo' : ''}</option>)}</select></label><button type="button" onClick={() => onGo('vahan')}>Manage VAHAN data</button></div>
      <details className="project-settings-limits"><summary>Layer sources and limits</summary><div><p><strong>Boundary:</strong> {String(analysis?.source_metadata.boundary?.source || source?.boundary.name || 'Project area')}. Officer-drawn areas are planning inputs, not surveyed boundaries.</p><p><strong>Roads and activity places:</strong> <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a> via Overpass. Coverage and freshness vary by area.</p><p><strong>Known chargers:</strong> Dated directory records; presence and operating status need verification. Nearby records up to 25 km outside the boundary inform new analyses.</p><p><strong>VAHAN:</strong> Historical registration flows provide regional context, not live vehicle stock or site-level demand.</p><p><strong>Site feasibility:</strong> Land, road access, power capacity and permits require field checks.</p></div></details>
    </section>

    <section className="private-section project-settings-card" id="project-area"><div className="project-settings-card-head"><MapPinned size={20} /><div><h3>Project area</h3><p>{project.geography_type.replace(/_/g, ' ')} · {project.district ? `${project.district}, ` : ''}{project.state}</p></div></div>
      <div className="project-settings-actions"><button type="button" onClick={() => onGo('inputs')}>Edit geography <ArrowUpRight size={15} /></button>{drawnArea && canEdit && <button type="button" onClick={onEditBoundary}>Edit drawn boundary <ArrowUpRight size={15} /></button>}<button type="button" onClick={() => onGo('gis')}>Open GIS map <ArrowUpRight size={15} /></button></div>
    </section>

    <section className="private-section project-settings-card" id="project-management"><div className="project-settings-card-head"><ShieldCheck size={20} /><div><h3>Project management</h3><p>Name, access and lifecycle controls.</p></div></div>
      <div className="project-settings-grid"><label>Project name<input value={name} maxLength={200} minLength={3} disabled={!canEdit || busy} onChange={(event) => setName(event.target.value)} /></label><div className="project-settings-name-action"><button type="button" disabled={!canEdit || busy || name.trim() === project.name || name.trim().length < 3} onClick={() => void saveProject({ name: name.trim() }, 'Project renamed.')}>Save name</button></div></div>
      <div className="project-settings-management-row"><div><strong>Access</strong><p>{project.access === 'owner' ? 'Invite approved officers by email and choose their project role.' : `Your access: ${project.access}. The project owner manages assignments.`}</p></div></div>
      {project.access === 'owner' && <div className="project-settings-members"><div className="project-settings-member-invite"><label>Officer email<input type="email" value={memberEmail} onChange={(event) => setMemberEmail(event.target.value)} placeholder="officer@example.gov.in" /></label><label>Role<select value={memberRole} onChange={(event) => setMemberRole(event.target.value as 'viewer' | 'editor')}><option value="viewer">Viewer</option><option value="editor">Editor</option></select></label><button type="button" disabled={busy || !memberEmail.includes('@')} onClick={() => void inviteMember()}>Add officer</button></div>
        {members.length ? <div className="project-settings-member-list">{members.map((member) => <div key={member.officer_id}><div><strong>{member.name}</strong><small>{member.email}</small></div><select aria-label={`Role for ${member.name}`} disabled={busy} value={member.project_role} onChange={(event) => void changeRole(member, event.target.value as 'viewer' | 'editor')}><option value="viewer">Viewer</option><option value="editor">Editor</option></select>{revokingId === member.officer_id ? <div className="project-settings-member-confirm"><button type="button" disabled={busy} onClick={() => void revokeMember(member.officer_id)}>Confirm</button><button type="button" onClick={() => setRevokingId(null)}>Cancel</button></div> : <button type="button" onClick={() => setRevokingId(member.officer_id)}>Remove</button>}</div>)}</div> : <p className="project-settings-note">No other officers have access.</p>}</div>}
      <div className="project-settings-management-row"><div><strong>{project.status === 'archived' ? 'Archived project' : 'Archive project'}</strong><p>{project.status === 'archived' ? 'Restore the project to planning when work resumes.' : 'Keep the project and analysis history while marking it inactive.'}</p></div><button type="button" disabled={!canEdit || busy} onClick={() => void saveProject({ status: project.status === 'archived' ? 'planning' : 'archived' }, project.status === 'archived' ? 'Project restored.' : 'Project archived.')}>{project.status === 'archived' ? 'Restore' : 'Archive'}</button></div>
      {project.access === 'owner' && <div className="project-settings-management-row danger"><div><strong>Delete project</strong><p>Permanently removes the project, imported datasets and analyses.</p></div><button type="button" onClick={() => setConfirmDelete(true)}><Trash2 size={15} />Delete</button></div>}
      {confirmDelete && <div className="project-settings-delete" role="group" aria-label="Confirm project deletion"><strong>Delete {project.name}?</strong><p>This cannot be undone. Type the project name to confirm.</p><input value={deleteName} onChange={(event) => setDeleteName(event.target.value)} autoComplete="off" aria-label="Project name confirmation" /><div><button type="button" onClick={() => { setConfirmDelete(false); setDeleteName('') }}>Cancel</button><button type="button" disabled={busy || deleteName !== project.name} onClick={() => void removeProject()}>Delete permanently</button></div></div>}
    </section>
    </div></div>
  </div>
}
