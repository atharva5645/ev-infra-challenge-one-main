import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, Download, Eye, FileDown, FileText, ShieldAlert } from 'lucide-react'
import { getGisAnalyses, type GisAnalysis } from '../services/gisApi'
import { getScenarios, type Scenario } from '../services/budgetApi'
import { archiveReport, downloadReport, finalizeReport, generateReport, listReports, previewReport, previewReportPdf,
  type ReportEdits, type ReportMetadata, type ReportPreview, type ReportRemarks } from '../services/reportApi'
import './projectReport.css'

const emptyRemarks: ReportRemarks = { observations: '', implementation_notes: '', administrative_remarks: '' }
const emptyEdits: ReportEdits = { executive_summary: '', registration_analysis: '', location_notes: '', budget_notes: '', recommendations: '' }
const narrativeFields: { key: keyof ReportEdits; label: string; hint: string }[] = [
  { key: 'executive_summary', label: 'Executive summary', hint: 'Add context for the decision makers reviewing this plan.' },
  { key: 'registration_analysis', label: 'Registration analysis', hint: 'Explain any local context behind the saved VAHAN figures.' },
  { key: 'location_notes', label: 'Location notes', hint: 'Describe site priorities or field checks for the mapped locations.' },
  { key: 'budget_notes', label: 'Budget notes', hint: 'Add funding assumptions or procurement considerations.' },
  { key: 'recommendations', label: 'Final recommendations', hint: 'State the next steps you want included in the report.' },
]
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
  const [readyKey, setReadyKey] = useState('')
  const [remarks, setRemarks] = useState<ReportRemarks>(emptyRemarks)
  const [edits, setEdits] = useState<ReportEdits>(emptyEdits)
  const [loading, setLoading] = useState(true)
  const [working, setWorking] = useState(false)
  const [previewWorking, setPreviewWorking] = useState(false)
  const [pdfUrl, setPdfUrl] = useState('')
  const [previewSignature, setPreviewSignature] = useState('')
  const [previewFingerprint, setPreviewFingerprint] = useState('')
  const autoPreviewKey = useRef('')
  const latestInputSignature = useRef('')
  const [error, setError] = useState('')

  const inputSignature = JSON.stringify({ projectId, scenarioId, gisVersion, remarks, edits })
  latestInputSignature.current = inputSignature
  const previewUpToDate = Boolean(pdfUrl && previewFingerprint) && previewSignature === inputSignature

  useEffect(() => { setPdfUrl(''); setPreviewSignature(''); setPreviewFingerprint('') }, [projectId, scenarioId, gisVersion])
  useEffect(() => () => { if (pdfUrl) URL.revokeObjectURL(pdfUrl) }, [pdfUrl])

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
    const key = `${projectId}:${scenarioId}:${gisVersion}`
    setPreview(null); setReadyKey('')
    void previewReport(projectId, scenarioId || undefined, gisVersion || undefined)
      .then((result) => { if (live) { setPreview(result); setReadyKey(key) } })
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
  async function openTemplatePreview() {
    setPreviewWorking(true); setError('')
    const requestSignature = inputSignature
    try {
      const { pdf, fingerprint } = await previewReportPdf(projectId, scenarioId, gisVersion, remarks, edits)
      if (latestInputSignature.current === requestSignature) {
        setPdfUrl(URL.createObjectURL(pdf))
        setPreviewSignature(requestSignature)
        setPreviewFingerprint(fingerprint)
      }
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not preview the report PDF.') }
    finally { setPreviewWorking(false) }
  }
  useEffect(() => {
    const key = `${projectId}:${scenarioId}:${gisVersion}`
    if (!preview || readyKey !== key || autoPreviewKey.current === key) return
    autoPreviewKey.current = key
    void openTemplatePreview()
  }, [projectId, scenarioId, gisVersion, preview, readyKey])
  async function archive(report: ReportMetadata) {
    setWorking(true); setError('')
    try {
      const updated = await archiveReport(projectId, report.id)
      setReports((current) => current.map((item) => item.id === updated.id ? updated : item))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not archive report.') }
    finally { setWorking(false) }
  }

  const context = preview?.report
  const previewBlocker = !preview ? 'Loading saved project data…' : ''
  return <section className="private-section project-report" aria-labelledby="project-report-title">
    <header className="project-report-heading"><div><h2 id="project-report-title">Planning report</h2><p>Prepare a five-page, versioned PDF from saved project data.</p></div><span><FileText size={17} /> {reports.length} version{reports.length === 1 ? '' : 's'}</span></header>
    {error && <p role="alert" className="private-error">{error}</p>}
    {loading ? <p>Loading report data…</p> : <>
      <div className={`project-report-grid${pdfUrl ? ' has-pdf-preview' : ''}`}>
        <div className="project-report-panel">
          <h3>Review saved versions</h3>
          <div className="project-report-selects"><label>Budget scenario<select value={scenarioId} onChange={(event) => setScenarioId(Number(event.target.value))} disabled={!scenarios.length}>{scenarios.length ? scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.name} · {date(scenario.created_at)}</option>) : <option value={0}>No saved scenario</option>}</select></label>
            <label>GIS analysis<select value={gisVersion} onChange={(event) => setGisVersion(Number(event.target.value))} disabled={!analyses.length}>{analyses.length ? analyses.map((analysis) => <option key={analysis.version_number} value={analysis.version_number}>Version {analysis.version_number} · {date(analysis.created_at)}</option>) : <option value={0}>No saved analysis</option>}</select></label></div>
          {!preview ? <p>Loading saved report inputs…</p> : preview.ready ? <div className="project-report-ready"><CheckCircle2 size={18} /><span>Saved data is ready for review.</span></div> :
            <div className="project-report-missing"><div><ShieldAlert size={18} /><strong>Preview available; finish these before saving</strong></div><ul>{preview.missing.map((item) => <li key={item}>{item}</li>)}</ul><div className="project-report-fix-links"><button onClick={() => onGo('vahan')}>VAHAN data</button><button onClick={() => onGo('gis')}>GIS analysis</button><button onClick={() => onGo('budget')}>Budget planning</button></div></div>}
          <details className="project-report-editing"><summary>Customize report wording</summary><p>These notes are added to the five report pages. Saved figures, scores, maps and costs remain tied to the selected data versions.</p><div className="project-report-remarks">{narrativeFields.map(({ key, label, hint }) => <label key={key}>{label}<textarea disabled={!canEdit} maxLength={500} value={edits[key]} onChange={(event) => setEdits({ ...edits, [key]: event.target.value })} placeholder={hint} /></label>)}</div></details>
          <h3>Officer remarks</h3>
          <div className="project-report-remarks"><label>Final observations<textarea disabled={!canEdit} maxLength={1500} value={remarks.observations} onChange={(event) => setRemarks({ ...remarks, observations: event.target.value })} /></label><label>Implementation notes<textarea disabled={!canEdit} maxLength={1500} value={remarks.implementation_notes} onChange={(event) => setRemarks({ ...remarks, implementation_notes: event.target.value })} /></label><label>Administrative remarks<textarea disabled={!canEdit} maxLength={1500} value={remarks.administrative_remarks} onChange={(event) => setRemarks({ ...remarks, administrative_remarks: event.target.value })} /></label></div>
          {canEdit && <><button className="private-primary project-report-generate" disabled={!preview?.ready || !previewUpToDate || working} onClick={() => void act(() => generateReport(projectId, scenarioId, gisVersion, remarks, edits, previewFingerprint))}><FileDown size={17} /> {working ? 'Generating…' : 'Save reviewed report'}</button>{preview?.ready && !previewUpToDate && <p className="project-report-review-note">Preview the current wording before saving a report version.</p>}</>}
        </div>
        <div className="project-report-panel project-report-preview">
          <div className="project-report-preview-head"><h3>Report template</h3><button type="button" disabled={Boolean(previewBlocker) || previewWorking} title={previewBlocker || 'Render the five-page report template'} aria-describedby={previewBlocker ? 'project-report-preview-blocker' : undefined} onClick={() => void openTemplatePreview()}><Eye size={16} /> {previewWorking ? 'Rendering…' : pdfUrl ? 'Refresh preview' : 'Preview PDF'}</button></div>
          {previewBlocker && <p id="project-report-preview-blocker" className="project-report-preview-blocker" role="status">{previewBlocker}</p>}
          {pdfUrl ? <div className="project-report-pdf">{!previewUpToDate && <p className="project-report-preview-blocker" role="status">Your edits are not in this preview yet. Select Refresh preview to review the latest wording.</p>}<iframe title="Five-page planning report preview" src={pdfUrl} /><a href={pdfUrl} target="_blank" rel="noopener noreferrer">Open full-size preview</a><small>Preview uses available saved data and your reviewed wording. Missing inputs are clearly marked and must be completed before saving.</small></div> : !context ? <p className="project-report-empty">Loading the report preview…</p> : <>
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
