import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { getVahanSummary, importVahan, listVahanDatasets, previewVahan, selectVahanDataset, type VahanDataset, type VahanPreview, type VahanSummary } from '../services/vahanApi'

const number = (value: number) => value.toLocaleString('en-IN')

export default function VahanIntelligence({ projectId, canEdit }: { projectId: number; canEdit: boolean }) {
  const [summary, setSummary] = useState<VahanSummary | null>(null)
  const [datasets, setDatasets] = useState<VahanDataset[]>([])
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<VahanPreview | null>(null)
  const [sourceName, setSourceName] = useState('')
  const [sourceType, setSourceType] = useState('other')
  const [extractionDate, setExtractionDate] = useState('')
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const reload = useCallback(async () => {
    const nextSummary = await getVahanSummary(projectId)
    const nextDatasets = await listVahanDatasets(projectId)
    setSummary(nextSummary); setDatasets(nextDatasets)
  }, [projectId])
  useEffect(() => { void reload().catch((reason: Error) => setError(reason.message)) }, [reload])

  async function inspect() {
    if (!file) return
    setBusy(true); setError(''); setPreview(null)
    try { setPreview(await previewVahan(projectId, file)) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Preview failed.') }
    finally { setBusy(false) }
  }
  async function importFile(event: FormEvent) {
    event.preventDefault()
    if (!file || !preview?.valid) return
    setBusy(true); setError('')
    try {
      await importVahan(projectId, file, { source_name: sourceName, source_type: sourceType, extraction_date: extractionDate, notes })
      setPreview(null); setFile(null); await reload()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Import failed.') }
    finally { setBusy(false) }
  }
  async function chooseDataset(datasetId: string) {
    setBusy(true); setError('')
    try { await selectVahanDataset(projectId, datasetId); await reload() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not select dataset.') }
    finally { setBusy(false) }
  }

  const dataset = summary?.dataset
  const quality = summary?.data_quality
  const maxMonth = Math.max(1, ...(summary?.monthly_registrations.map((row) => row.registrations) || []))
  return <section className="private-section vahan-section" aria-labelledby="vahan-title">
    <h2 id="vahan-title">VAHAN Data Intelligence</h2>
    <p>Historical EV registration flows for this project. Registrations measure activity during a period; they do not establish the current active EV population.</p>
    {error && <p role="alert" className="private-error">{error}</p>}
    {!summary && !error && <p>Loading registration data…</p>}
    {summary && <>
      {dataset ? <div className="vahan-source">
        <strong>{dataset.source_name}</strong> <span className="vahan-badge">{dataset.source_type === 'synthetic' ? 'Synthetic demonstration' : 'Imported — unverified'}</span>
        <p>Version {dataset.version_number} · {dataset.date_start} to {dataset.date_end} · Registration flow</p>
        {dataset.source_type === 'synthetic' && <p><strong>Demonstration only. Not suitable for official planning decisions.</strong></p>}
        <details className="vahan-source-details"><summary>View source and verification details</summary>
          <p>File: {dataset.original_filename || 'No file name'} · Extraction date: {dataset.extraction_date || 'Not recorded'}</p>
          <p>Added: {new Date(dataset.created_at).toLocaleString('en-IN')} · Verification: {dataset.verification_status.replace(/_/g, ' ')}</p>
          {dataset.notes && <p>{dataset.notes}</p>}
        </details>
      </div> : <p>No dataset covers this project geography. Import an aggregate CSV or XLSX to begin.</p>}
      {dataset && <>
        <div className="vahan-metrics"><div><strong>{number(summary.recorded_ev_registrations || 0)}</strong><span>Registrations in selected dataset</span></div><div><strong>Unavailable</strong><span>Current active EV population</span></div><div><strong>{quality?.months_represented ?? 0}</strong><span>Months represented</span></div></div>
        <p>{summary.current_active_ev_population_note}</p>
        <details className="vahan-data-details"><summary>Explore registration breakdown</summary>
        <h3>Annual registrations</h3>
        <table className="vahan-table"><thead><tr><th>Year</th><th>Recorded registrations</th><th>Coverage</th><th>Year-on-year growth</th></tr></thead><tbody>{summary.annual_registrations.map((row) => <tr key={row.year}><td>{row.year}</td><td>{number(row.registrations)}</td><td>{row.months_recorded}/12 months {row.complete_year ? '' : '— partial'}</td><td>{row.growth_rate_pct === null ? 'Unavailable' : `${row.growth_rate_pct}%`}</td></tr>)}</tbody></table>
        <h3>Monthly registration flow</h3>
        <div className="vahan-months">{summary.monthly_registrations.map((row) => <div className="vahan-month" key={`${row.year}-${row.month}`}><span>{row.year}-{String(row.month).padStart(2, '0')}</span><div className="vahan-track"><div style={{ width: `${row.registrations / maxMonth * 100}%` }} /></div><strong>{number(row.registrations)}</strong></div>)}</div>
        <h3>Vehicle category breakdown</h3>
        <table className="vahan-table"><thead><tr><th>Category</th><th>Recorded registrations</th></tr></thead><tbody>{Object.entries(summary.vehicle_categories).map(([category, count]) => <tr key={category}><td>{category}</td><td>{number(count)}</td></tr>)}</tbody></table>
        <h3>Data integrity</h3>
        <p>{quality?.row_count ?? 0} rows · {quality?.months_represented ?? 0} of {quality?.total_months_in_range ?? 0} months represented · {quality?.unknown_vehicle_classes ?? 0} rows with unmapped classes</p>
        {quality?.missing_months.length ? <p>Missing months within range: {quality.missing_months.join(', ')}</p> : null}
        {quality?.warnings.length ? <ul>{quality.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul> : <p>No quality warnings recorded.</p>}
        <p>{summary.methodology}</p>
        </details>
      </>}
      <details className="vahan-data-details"><summary>Dataset versions ({datasets.length})</summary>
        {datasets.length ? <table className="vahan-table"><thead><tr><th>Version</th><th>Source</th><th>Period</th><th>Status</th><th>Selection</th></tr></thead><tbody>{datasets.map((item) => <tr key={item.dataset_id}><td>{item.version_number}</td><td>{item.source_name}</td><td>{item.date_start}–{item.date_end}</td><td>{item.source_type === 'synthetic' ? 'Synthetic' : 'Imported — unverified'}</td><td>{item.active ? 'Active' : canEdit ? <button type="button" disabled={busy} onClick={() => void chooseDataset(item.dataset_id)}>Use this version</button> : '—'}</td></tr>)}</tbody></table> : <p>No versions yet.</p>}
      </details>
    </>}
    {canEdit && <details className="vahan-import-panel" open={!dataset}><summary>Import a registration dataset</summary><form className="private-form vahan-import" onSubmit={(event) => void importFile(event)}><h3>Import aggregate registrations</h3><p>CSV or XLSX, up to 5 MB and 10,000 rows. Required columns: state, district, year, month, vehicle category, fuel type, registration count. Optional: RTO. Only electric rows matching this project geography are accepted.</p>
      <label>Dataset file<input type="file" accept=".csv,.xlsx" onChange={(event) => { setFile(event.target.files?.[0] || null); setPreview(null) }} /></label>
      <button type="button" disabled={!file || busy} onClick={() => void inspect()}>Preview and validate</button>
      {preview && <div className="vahan-preview"><strong>{preview.valid ? 'Valid for import' : 'Validation errors'}</strong><p>{preview.quality.row_count} valid rows · {preview.quality.months_represented} months represented</p>{preview.errors.length > 0 && <ul>{preview.errors.map((item, index) => <li key={index}>{item}</li>)}</ul>}{preview.quality.warnings.length > 0 && <ul>{preview.quality.warnings.map((item, index) => <li key={index}>{item}</li>)}</ul>}<details><summary>Preview first {preview.preview.length} rows and column mapping</summary><pre>{JSON.stringify({ mapping: preview.column_mapping, rows: preview.preview }, null, 2)}</pre></details></div>}
      <label>Source name<input required minLength={3} maxLength={240} value={sourceName} onChange={(event) => setSourceName(event.target.value)} /></label>
      <label>Source type<select value={sourceType} onChange={(event) => setSourceType(event.target.value)}><option value="other">Other aggregate</option><option value="official_aggregate">Official aggregate (self declared; unverified)</option></select></label>
      <label>Extraction date<input type="date" value={extractionDate} onChange={(event) => setExtractionDate(event.target.value)} /></label>
      <label className="vahan-notes">Provenance notes<textarea maxLength={4000} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
      <button className="private-primary" disabled={!preview?.valid || busy}>{busy ? 'Working…' : 'Import as new version'}</button>
    </form></details>}
  </section>
}
