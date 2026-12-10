import { useEffect, useState } from 'react'
import { CheckCircle2, Download, FileDown, FileText, ShieldAlert } from 'lucide-react'
import { getGisAnalyses, type GisAnalysis } from '../services/gisApi'
import { getScenarios, type Scenario } from '../services/budgetApi'
import { archiveReport, downloadReport, finalizeReport, generateReport, listReports, previewReport,
  type ReportMetadata, type ReportPreview, type ReportRemarks } from '../services/reportApi'
import './projectReport.css'

const emptyRemarks: ReportRemarks = { observations: '', implementation_notes: '', administrative_remarks: '' }
const date = (value: string) => new Date(value).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

export default function ProjectReport({ projectId, canEdit, onGo }: {
  projectId: number; canEdit: boolean; onGo: (tab: 'vahan' | 'gis' | 'budget') => void
}) {
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [analyses, setAnalyses] = useState<GisAnalysis[]>([])
  const [reports, setReports] = useState<ReportMetadata[]>([])
  const [scenarioId, setScenarioId] = useState(0)
  const [gisVersion, setGisVersion] = useState(0)
  const [preview, setPreview] = useState<ReportPreview | null>(null)
  const [remarks, setRemarks] = useState<ReportRemarks>(emptyRemarks)
  const [loading, setLoading] = useState(true)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let live = true
    setLoading(true)
    void Promise.all([getScenarios(projectId), getGisAnalyses(projectId), listReports(projectId)]).then(([saved, gis, versions]) => {
      if (!live) return
      setScenarios(saved); setAnalyses(gis); setReports(versions)
      setScenarioId(saved[0]?.id || 0); setGisVersion(gis[0]?.version_number || 0)
    }).catch((reason: Error) => { if (live) setError(reason.message) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [projectId])

  useEffect(() => {
    if (loading) return
    let live = true
    setPreview(null)
    void previewReport(projectId, scenarioId || undefined, gisVersion || undefined)
      .then((result) => { if (live) setPreview(result) })
      .catch((reason: Error) => { if (live) setError(reason.message) })
    return () => { live = false }
  }, [projectId, scenarioId, gisVersion, loading])

  async function act(action: () => Promise<ReportMetadata>) {
    setWorking(true); setError('')
    try {
      const report = await action()
      setReports((current) => [report, ...current])
      return report
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Report request failed.') }
    finally { setWorking(false) }
    return null
  }
  async function download(report: ReportMetadata) {
    setError('')
    try { await downloadReport(projectId, report) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Download failed.') }
  }
  async function archive(report: ReportMetadata) {
    setWorking(true); setError('')
    try {
      const updated = await archiveReport(projectId, report.id)
      setReports((current) => current.map((item) => item.id === updated.id ? updated : item))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not archive report.') }
    finally { setWorking(false) }
  }

  const context = preview?.report
  return <section className="private-section project-report" aria-labelledby="project-report-title">
    <header className="project-report-heading"><div><h2 id="project-report-title">Planning report</h2><p>Prepare a five-page, versioned PDF from saved project data.</p></div><span><FileText size={17} /> {reports.length} version{reports.length === 1 ? '' : 's'}</span></header>
    {error && <p role="alert" className="private-error">{error}</p>}
    {loading ? <p>Loading report data…</p> : <>
      <div className="project-report-grid">
        <div className="project-report-panel">
          <h3>Review saved versions</h3>
          <div className="project-report-selects"><label>Budget scenario<select value={scenarioId} onChange={(event) => setScenarioId(Number(event.target.value))} disabled={!scenarios.length}>{scenarios.length ? scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.name} · {date(scenario.created_at)}</option>) : <option value={0}>No saved scenario</option>}</select></label>
            <label>GIS analysis<select value={gisVersion} onChange={(event) => setGisVersion(Number(event.target.value))} disabled={!analyses.length}>{analyses.length ? analyses.map((analysis) => <option key={analysis.version_number} value={analysis.version_number}>Version {analysis.version_number} · {date(analysis.created_at)}</option>) : <option value={0}>No saved analysis</option>}</select></label></div>
          {!preview ? <p>Checking report readiness…</p> : preview.ready ? <div className="project-report-ready"><CheckCircle2 size={18} /><span>Ready to generate from the selected saved versions.</span></div> :
            <div className="project-report-missing"><div><ShieldAlert size={18} /><strong>Report cannot be generated yet</strong></div><ul>{preview.missing.map((item) => <li key={item}>{item}</li>)}</ul><div className="project-report-fix-links"><button onClick={() => onGo('vahan')}>VAHAN data</button><button onClick={() => onGo('gis')}>GIS analysis</button><button onClick={() => onGo('budget')}>Budget planning</button></div></div>}
          <h3>Officer remarks</h3>
          <div className="project-report-remarks"><label>Final observations<textarea disabled={!canEdit} maxLength={1500} value={remarks.observations} onChange={(event) => setRemarks({ ...remarks, observations: event.target.value })} /></label><label>Implementation notes<textarea disabled={!canEdit} maxLength={1500} value={remarks.implementation_notes} onChange={(event) => setRemarks({ ...remarks, implementation_notes: event.target.value })} /></label><label>Administrative remarks<textarea disabled={!canEdit} maxLength={1500} value={remarks.administrative_remarks} onChange={(event) => setRemarks({ ...remarks, administrative_remarks: event.target.value })} /></label></div>
          {canEdit && <button className="private-primary project-report-generate" disabled={!preview?.ready || working || !scenarioId || !gisVersion} onClick={() => void act(() => generateReport(projectId, scenarioId, gisVersion, remarks))}><FileDown size={17} /> {working ? 'Generating…' : 'Generate planning report'}</button>}
        </div>
        <div className="project-report-panel project-report-preview">
          <h3>Report preview</h3>
          {!context ? <p className="project-report-empty">Complete the missing inputs to see the planning summary.</p> : <>
            <div className="project-report-preview-title"><strong>{context.project.name}</strong><span>{context.project.region} · Target {context.project.target_year}</span></div>
            <div className="project-report-impact"><h4>Planning impact</h4><div><span><small>Planning budget</small><b>{context.project.budget}</b></span><span><small>Funded sites</small><b>{context.budget.funded_count}</b></span><span><small>Selected CAPEX</small><b>{context.budget.capex}</b></span><span><small>Annual OPEX</small><b>{context.budget.annual_opex}</b></span><span><small>Scenario remaining</small><b>{context.budget.remaining}</b></span><span><small>Gap cells near sites</small><b>{context.impact.high_gap_near_funded} / {context.impact.high_gap_baseline}</b></span></div></div>
            <div className="project-report-outline"><strong>Five pages</strong><ol><li>Executive summary</li><li>EV & infrastructure analysis</li><li>Recommended charging locations</li><li>Budget & expected impact</li><li>Final recommendations</li></ol></div>
            <p className="project-report-source">VAHAN v{context.vahan.version} · GIS v{context.gis.version} · Budget scenario {context.budget.scenario_id} · Cost assumptions v{context.budget.cost_assumption_version}</p>
            <p className="project-report-source">{context.vahan.status}. Planning estimate; field verification required.</p>
          </>}
        </div>
      </div>
      <div className="project-report-versions"><div className="project-report-versions-head"><h3>Report versions</h3><span>Generated PDFs stay unchanged when project data changes.</span></div>
        {!reports.length ? <p>No report versions generated yet.</p> : <div className="project-report-version-list">{reports.map((report) => <div key={report.id} className="project-report-version"><div><strong>{report.report_id}</strong><span className={`project-report-status ${report.status}`}>{report.status}</span><small>{date(report.generated_at)} · GIS v{report.gis_analysis_version} · Scenario {report.budget_scenario_id}</small></div><div className="project-report-version-actions"><button onClick={() => void download(report)}><Download size={15} /> Download PDF</button>{canEdit && report.status === 'draft' && <button disabled={working} onClick={() => void act(() => finalizeReport(projectId, report.id))}>Finalize as new version</button>}{canEdit && report.status !== 'archived' && <button disabled={working} onClick={() => void archive(report)}>Archive</button>}</div></div>)}</div>}
      </div>
    </>}
  </section>
}
