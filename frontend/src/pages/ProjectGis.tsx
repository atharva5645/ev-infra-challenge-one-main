import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import ProjectGisMap, { type GisVisibility } from './ProjectGisMap'
import ProjectGisOverview from './ProjectGisOverview'
import './projectGis.css'
import { addManualGisCandidate, deleteManualGisCandidate, getGisAnalyses, getGisAnalysis, getGisCandidates, getGisGaps, getGisLayers,
  getGisSourceStatus, refreshGisCandidates, runGisAnalysis, updateGisCandidate,
  type GisAnalysis, type GisCandidate, type GisCell, type GisLayers, type GisSourceStatus } from '../services/gisApi'

const initialVisibility: GisVisibility = { boundary: true, chargers: true, borderChargers: true, gaps: true, roads: false, candidates: true, pois: false }
const count = (value: number) => value.toLocaleString('en-IN')
const readableDate = (value?: string | null) => value && !Number.isNaN(Date.parse(value)) ? new Date(value).toLocaleString('en-IN') : 'Unavailable'

export default function ProjectGis({ projectId, canEdit, budgetInr }: { projectId: number; canEdit: boolean; budgetInr: number }) {
  const [layers, setLayers] = useState<GisLayers | null>(null)
  const [analysis, setAnalysis] = useState<GisAnalysis | null>(null)
  const [versions, setVersions] = useState<GisAnalysis[]>([])
  const [viewVersion, setViewVersion] = useState<number | undefined>(undefined)
  const [cells, setCells] = useState<GisCell[]>([])
  const [candidates, setCandidates] = useState<GisCandidate[]>([])
  const [sourceStatus, setSourceStatus] = useState<GisSourceStatus | null>(null)
  const [selected, setSelected] = useState<GisCandidate | null>(null)
  const [pendingRemoval, setPendingRemoval] = useState<GisCandidate | null>(null)
  const [removeError, setRemoveError] = useState('')
  const cancelRemovalRef = useRef<HTMLButtonElement | null>(null)
  const [visibility, setVisibility] = useState(initialVisibility)
  const [picked, setPicked] = useState<{ latitude: number; longitude: number } | null>(null)
  const [manualPicking, setManualPicking] = useState(false)
  const [manualName, setManualName] = useState('')
  const [manualNotes, setManualNotes] = useState('')
  const [planningNotes, setPlanningNotes] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [view, setView] = useState<'map' | 'candidates'>('map')

  const reload = useCallback(async (version?: number) => {
    const [nextLayers, nextVersions, nextAnalysis, nextGaps, nextCandidates, nextStatus] = await Promise.all([
      getGisLayers(projectId, version), getGisAnalyses(projectId).catch((reason: { status?: number }) => {
        if (reason.status === 404) return []
        throw reason
      }), getGisAnalysis(projectId, version), getGisGaps(projectId, version), getGisCandidates(projectId, version),
      getGisSourceStatus(projectId).catch((reason: { status?: number }) => {
        if (reason.status === 404) return null
        throw reason
      }),
    ])
    setLayers(nextLayers); setVersions(nextVersions); setAnalysis(nextAnalysis); setCells(nextGaps.cells); setCandidates(nextCandidates.candidates)
    setSourceStatus(nextStatus)
    setSelected((current) => nextCandidates.candidates.find((candidate) => candidate.candidate_id === current?.candidate_id) || null)
  }, [projectId])
  useEffect(() => {
    setLoading(true)
    void reload(viewVersion).catch((reason: Error) => setError(reason.message)).finally(() => setLoading(false))
  }, [reload, viewVersion])

  async function analyze() {
    setBusy(true); setError('')
    try { await runGisAnalysis(projectId); setViewVersion(undefined); await reload() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'GIS analysis failed.') }
    finally { setBusy(false) }
  }
  async function retryCandidates() {
    setBusy(true); setError('')
    try { await refreshGisCandidates(projectId); setViewVersion(undefined); await reload() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Candidate generation could not be retried.') }
    finally { setBusy(false) }
  }
  async function changeStatus(candidate: GisCandidate, status: string, notes?: string) {
    setBusy(true); setError('')
    try {
      const updated = await updateGisCandidate(projectId, candidate.candidate_id,
        notes === undefined ? { recommendation_status: status } : { recommendation_status: status, planning_notes: notes })
      setCandidates((items) => items.map((item) => item.candidate_id === updated.candidate_id ? updated : item))
      setSelected(updated); setPlanningNotes(updated.planning_notes || '')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Candidate update failed.') }
    finally { setBusy(false) }
  }
  async function addManual(event: FormEvent) {
    event.preventDefault()
    if (!picked) return
    setBusy(true); setError('')
    try {
      const item = await addManualGisCandidate(projectId, { name: manualName, ...picked, planning_notes: manualNotes })
      setCandidates((items) => [...items, item]); setSelected(item); setPlanningNotes(item.planning_notes || '')
      setPicked(null); setManualPicking(false); setManualName(''); setManualNotes('')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Manual candidate could not be added.') }
    finally { setBusy(false) }
  }
  useEffect(() => { if (pendingRemoval) cancelRemovalRef.current?.focus() }, [pendingRemoval])
  function requestRemoval(candidate: GisCandidate) {
    if (candidate.source_type !== 'officer_manual' || !canEdit || !viewingLatest) return
    setRemoveError(''); setPendingRemoval(candidate)
  }
  async function removeManual() {
    if (!pendingRemoval || busy) return
    setBusy(true); setRemoveError('')
    try {
      await deleteManualGisCandidate(projectId, pendingRemoval.candidate_id)
      setCandidates((items) => items.filter((item) => item.candidate_id !== pendingRemoval.candidate_id))
      setSelected((item) => item?.candidate_id === pendingRemoval.candidate_id ? null : item)
      setPlanningNotes(''); setPendingRemoval(null)
    } catch (reason) { setRemoveError(reason instanceof Error ? reason.message : 'Could not remove this manual site.') }
    finally { setBusy(false) }
  }
  function selectCandidate(item: GisCandidate) {
    setSelected(item); setPlanningNotes(item.planning_notes || '')
  }
  function toggle(key: keyof GisVisibility) { setVisibility((current) => ({ ...current, [key]: !current[key] })) }
  const viewingLatest = !viewVersion || viewVersion === versions[0]?.version_number
  const activeCandidates = candidates.filter((candidate) => candidate.is_active !== false && candidate.recommendation_status !== 'rejected')

  return <>
    <div className="project-gis-navigation-wrap">
    <nav className="project-gis-navigation" aria-label="GIS workspace views">
      <button type="button" aria-current={view === 'map' ? 'page' : undefined} className={view === 'map' ? 'active' : ''} onClick={() => setView('map')}>Coverage map</button>
      <button type="button" aria-current={view === 'candidates' ? 'page' : undefined} className={view === 'candidates' ? 'active' : ''} onClick={() => setView('candidates')}>Candidate review <span>{activeCandidates.length}</span></button>
    </nav>
    </div>
    {view === 'map' && <section className="private-section project-gis-section" aria-labelledby="infrastructure-title">
      <div className="private-section-head"><div><h2 id="infrastructure-title">Infrastructure Analysis</h2><p>{layers?.boundary.metadata?.source_boundary_name || 'Selected state or district'}</p></div>
        {canEdit && <button className="private-primary" type="button" onClick={() => void analyze()} disabled={busy || loading || !layers}>{busy ? 'Analyzing…' : analysis ? 'Update analysis' : 'Run analysis'}</button>}
      </div>
      {error && <p className="private-error" role="alert">{error}</p>}
      {loading && <p>Loading project GIS layers…</p>}
      {layers && <>
        <ProjectGisOverview layers={layers} cells={cells} candidates={candidates} />
        {!analysis && <p className="project-gis-notice">Run analysis to see coverage gaps and candidate sites.</p>}
        {analysis && layers.analysis_geography_matches_project === false && <p className="project-gis-update-note" role="status"><strong>Area changed.</strong> Update the analysis to use the current boundary.</p>}
        {analysis && layers.analysis_geography_matches_project !== false && !analysis.source_metadata.charger_directory?.border_context_km && <p className="project-gis-update-note" role="status"><strong>Update recommended.</strong> This saved analysis has not counted nearby chargers across the border in its scores.</p>}
        {versions.length > 1 && <label className="project-gis-version">Analysis version <select value={viewVersion ?? ''} onChange={(event) => setViewVersion(event.target.value ? Number(event.target.value) : undefined)}><option value="">Latest version</option>{versions.map((item) => <option value={item.version_number} key={item.analysis_id}>Version {item.version_number} ({new Date(item.created_at).toLocaleDateString('en-IN')})</option>)}</select></label>}
        {layers.data_status === 'osm_snapshot_unavailable' && <p className="project-gis-update-note" role="status"><strong>Map data unavailable.</strong> Update the analysis to retry roads and activity points.</p>}
        <details className="project-gis-layer-panel"><summary>Map layers</summary><div className="project-gis-layers" aria-label="Map layers">{([
          ['boundary', 'State / district boundary'], ['chargers', `Chargers inside (${layers.chargers.length})`],
          ['borderChargers', `Nearby across border (${layers.nearby_chargers.length})`], ['gaps', 'Gap cells'],
          ['candidates', `Candidates (${activeCandidates.length} active)`], ['roads', 'Major roads'], ['pois', 'Activity POIs (zoom 11+)'],
        ] as [keyof GisVisibility, string][]).map(([key, label]) => <label key={key}><input type="checkbox" checked={visibility[key]} onChange={() => toggle(key)} />{label}</label>)}</div></details>
        <ProjectGisMap key={`${projectId}-${layers.boundary.metadata?.shape_id || layers.boundary.metadata?.source_boundary_name || ''}`} layers={layers} cells={cells} candidates={candidates} selected={selected} onSelect={selectCandidate}
          onRemove={canEdit && viewingLatest ? requestRemoval : undefined} budgetInr={budgetInr}
          visibility={visibility} picked={picked} onPick={canEdit && analysis && viewingLatest && layers.analysis_geography_matches_project !== false && manualPicking ? (point) => { setPicked(point); setManualPicking(false) } : undefined}
          candidateNotice={!analysis ? 'Run GIS analysis to generate candidate sites.' : activeCandidates.length === 0 && analysis.source_metadata.data_status === 'osm_snapshot_unavailable' ? 'No candidate sites in this version: mapped POIs were unavailable when it ran.' : activeCandidates.length === 0 ? 'No active candidate sites passed screening in this version.' : null} />
        <div className="project-gis-legend"><span><i className="gis-legend-charger" />Charger inside</span><span><i className="gis-legend-border-charger" />Charger across border</span><span><i className="gis-legend-gap" />High gap</span><span><i className="gis-legend-candidate gis-legend-site" />Potential site</span><span><i className="gis-legend-shortlist gis-legend-site" />Shortlisted</span><span><i className="gis-legend-rejected gis-legend-site" />Inactive</span><span><i className="gis-legend-manual gis-legend-site" />Manual</span></div>
        {sourceStatus && viewingLatest && <details className="project-gis-source-status" aria-label="GIS data status"><summary>Analysis details and data sources</summary>
          <div className="project-gis-source-head"><div><strong>GIS data status</strong><small>Latest analysis sources and candidate refresh</small></div>{canEdit && analysis && <button type="button" onClick={() => void retryCandidates()} disabled={busy}>{busy ? 'Retrying…' : 'Retry candidate generation'}</button>}</div>
          {analysis && <p className="project-gis-source-context">Updated {new Date(analysis.created_at).toLocaleString('en-IN')} · {count(analysis.summary.gap_cells)} coverage cells · {count(analysis.summary.candidate_pois_analyzed)} mapped locations screened. Scores are planning estimates; sites need field verification.</p>}
          <div className="project-gis-source-grid"><div><span>Boundary</span><strong>Verified snapshot</strong><small>{sourceStatus.boundary.name}</small></div><div><span>Known chargers</span><strong>{count(sourceStatus.known_chargers.count)} records</strong><small>Directory snapshot</small></div><div><span>OSM POIs</span><strong>{sourceStatus.osm_pois.status}</strong><small>{count(sourceStatus.osm_pois.feature_count)} features · {readableDate(sourceStatus.osm_pois.retrieved_at)}</small></div><div><span>Generated candidates</span><strong>{count(sourceStatus.candidates.count)} · {sourceStatus.candidates.status}</strong><small>Updated {readableDate(sourceStatus.candidates.last_updated_at)}</small></div></div>
          {sourceStatus.osm_pois.status === 'stale' && <p>Cached OSM data may be stale. Check locations before using them for planning.</p>}
          {sourceStatus.candidates.status === 'unavailable' && <p>Candidate generation unavailable: {sourceStatus.candidates.message} Known charger and gap layers remain available.</p>}
        </details>}
        {canEdit && analysis && viewingLatest && layers.analysis_geography_matches_project !== false && <details className="project-manual-site" open={manualPicking || Boolean(picked)}><summary>Add a manual planning candidate</summary><p>Choose a point on the map, then name it. A manual point is kept separate from OSM recommendations and still needs field verification.</p>
          {picked ? <form className="private-form" onSubmit={(event) => void addManual(event)}><p>Selected: {picked.latitude.toFixed(6)}, {picked.longitude.toFixed(6)}</p>
            <label>Candidate name<input required minLength={3} maxLength={240} value={manualName} onChange={(event) => setManualName(event.target.value)} /></label>
            <label>Planning note<textarea maxLength={4000} value={manualNotes} onChange={(event) => setManualNotes(event.target.value)} /></label>
            <div><button type="button" onClick={() => { setPicked(null); setManualPicking(false) }}>Cancel</button><button type="submit" className="private-primary" disabled={busy}>Add manual candidate</button></div>
          </form> : <button type="button" className="project-manual-pick" onClick={() => setManualPicking((active) => !active)}>{manualPicking ? 'Cancel point selection' : 'Choose point on map'}</button>}
        </details>}
        <details className="project-gis-provenance"><summary>Layer sources and limits</summary>
          <p><strong>Boundary:</strong> <a href={String(layers.boundary.metadata?.source_url || 'https://www.geoboundaries.org/')} target="_blank" rel="noreferrer">{String(layers.boundary.metadata?.source || 'geoBoundaries India')}</a>, {String(layers.boundary.metadata?.source_version || 'version unavailable')}, shape {String(layers.boundary.metadata?.shape_id || 'unavailable')}. Source name {String(layers.boundary.metadata?.source_boundary_name || 'unavailable')}; source year {String(layers.boundary.metadata?.boundary_year || 'unavailable')}; {String(layers.boundary.metadata?.license || 'license unavailable')}.</p>
          <p><strong>Roads and POIs:</strong> <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors (ODbL)</a> via Overpass, retrieved {layers.osm_metadata?.retrieved_at ? new Date(String(layers.osm_metadata.retrieved_at)).toLocaleString('en-IN') : 'unavailable'}. {String(layers.osm_metadata?.road_coverage || 'No cached road layer.')} Way coordinates may be Overpass bounding-box centers and require site verification.</p>
          <p><strong>Known chargers:</strong> BEE-attributed repository directory snapshot dated {analysis?.charger_snapshot_date || '26 Oct 2025'}. Nearby records are included up to {layers.border_context_km} km beyond the project boundary; straight-line distances are used in new analysis versions. Presence in this directory does not confirm current operation.</p>
          <p><strong>VAHAN context:</strong> {analysis?.source_metadata.vahan.dataset_id || 'Unavailable'} · {analysis?.source_metadata.vahan.source_type || 'unavailable'}. Historical registrations are regional context only; active stock and exact local demand are unavailable.</p>
          <p><strong>Electrical feasibility:</strong> Requires DISCOM and field verification.</p>
        </details>
      </>}
    </section>}

    {view === 'candidates' && <section className="private-section project-gis-section" aria-labelledby="locations-title">
      <div className="project-candidate-section-head"><h2 id="locations-title">Candidate locations</h2><div><span><strong>{activeCandidates.length}</strong> active</span><span><strong>{candidates.filter((item) => item.recommendation_status === 'shortlisted').length}</strong> shortlisted</span>{candidates.some((item) => item.is_active === false) && <span><strong>{candidates.filter((item) => item.is_active === false).length}</strong> inactive</span>}</div></div>
      {!analysis && <p>Run GIS analysis to generate candidate locations.</p>}
      {analysis && candidates.length === 0 && <p>{analysis.source_metadata.data_status === 'osm_snapshot_unavailable' ? 'No mapped candidate points were available when this analysis ran. The map still shows known chargers and gap cells; run a new analysis when OSM data is available.' : 'No suitable mapped candidate POIs were available in this analysis.'}</p>}
      {analysis && candidates.length > 0 && <div className="project-gis-results">
        <div className="project-candidate-list">{candidates.map((candidate, index) => <button type="button" key={candidate.candidate_id}
          className={`project-candidate-row${selected?.candidate_id === candidate.candidate_id ? ' selected' : ''}${candidate.is_active === false ? ' inactive' : ''}`}
          onClick={() => selectCandidate(candidate)}><span className="project-candidate-rank">{index + 1}</span><span><strong>{candidate.name}</strong><small>{candidate.poi_type.replace(/_/g, ' ')} · {candidate.recommendation_status.replace(/_/g, ' ')}</small></span><b>{candidate.suitability_score}/100</b></button>)}</div>
        <div className="project-candidate-detail">{selected ? <>
          <h3>{selected.name}</h3><span className="project-candidate-status">{selected.recommendation_status.replace(/_/g, ' ')}</span>
          <button type="button" className="project-candidate-map-link" onClick={() => setView('map')}>View on coverage map →</button>
          <div className="project-candidate-scores">{([
            ['Suitability', selected.suitability_score], ['Coverage gap', selected.coverage_gap_score],
            ['Road access', selected.road_access_score], ['Activity', selected.activity_score],
          ] as [string, number][]).map(([label, value]) => <div className="project-candidate-score" key={label}><div><span>{label}</span><b>{value}/100</b></div><progress max="100" value={value} aria-label={`${label}: ${value} out of 100`} /></div>)}</div>
          <p className="project-candidate-distance">Nearest known charger <strong>{selected.nearest_charger_distance_km === null ? 'Unavailable' : `${selected.nearest_charger_distance_km} km`}</strong><small>Straight-line distance</small></p>
          <details className="project-candidate-evidence"><summary>Source and coordinates</summary><p>{selected.latitude.toFixed(6)}, {selected.longitude.toFixed(6)} · {selected.source_object_id || 'Officer-selected point'}</p><p>{selected.source_type} · Retrieved {readableDate(selected.source_retrieved_at)}{selected.is_active === false ? ' · Inactive in latest source' : ''}</p></details>
          <details className="project-candidate-evidence"><summary>Why it was selected</summary><ul>{selected.reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul></details>
          <details className="project-candidate-evidence"><summary>Site checks required</summary><ul>{selected.pending_verification.map((requirement, index) => <li key={index}>{requirement}</li>)}</ul></details>
          {canEdit && <><div className="project-candidate-actions"><button type="button" disabled={busy} onClick={() => void changeStatus(selected, 'shortlisted')}>Shortlist</button><button type="button" disabled={busy} onClick={() => void changeStatus(selected, 'rejected')}>Reject</button><button type="button" disabled={busy} onClick={() => void changeStatus(selected, 'recommended')}>Restore</button>
            {viewingLatest && selected.source_type === 'officer_manual' && <button type="button" className="project-gis-remove-manual" disabled={busy} onClick={() => requestRemoval(selected)}>Remove manual site</button>}</div>
            <label className="project-candidate-note">Planning note<textarea maxLength={4000} value={planningNotes} onChange={(event) => setPlanningNotes(event.target.value)} /></label>
            <button type="button" className="private-primary" disabled={busy} onClick={() => void changeStatus(selected, selected.recommendation_status, planningNotes)}>Save note</button></>}
        </> : <p>Select a candidate to see its evidence, verification needs, and officer controls.</p>}</div>
      </div>}
    </section>}
    {pendingRemoval && <div className="project-gis-remove-overlay" role="presentation"><div className="project-gis-remove-dialog" role="alertdialog" aria-modal="true" aria-labelledby="remove-manual-title" aria-describedby="remove-manual-description">
      <h2 id="remove-manual-title">Remove manual site?</h2>
      <p id="remove-manual-description"><strong>{pendingRemoval.name}</strong> will be removed from the current map and candidate list. Earlier analysis versions will keep their history.</p>
      {removeError && <p className="private-error" role="alert">{removeError}</p>}
      <div className="project-gis-remove-actions"><button type="button" ref={cancelRemovalRef} disabled={busy} onClick={() => setPendingRemoval(null)}>Cancel</button>
        <button type="button" className="project-gis-remove-confirm" disabled={busy} onClick={() => void removeManual()}>{busy ? 'Removing…' : 'Remove site'}</button></div>
    </div></div>}
  </>
}
