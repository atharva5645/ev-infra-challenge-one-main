import { API_BASE } from './apiBase'
import { authMode, privateRequest } from './auth'
import { getCurrentUser } from './auth/demoAuthService'
import { idToken } from './auth/firebaseAuthService'

export type ReportRemarks = { observations: string; implementation_notes: string; administrative_remarks: string }
export type ReportEdits = { executive_summary: string; registration_analysis: string; location_notes: string; budget_notes: string; recommendations: string }
export type ReportMetadata = {
  id: number; report_id: string; report_version: number; project_id: number; project_revision: number
  vahan_dataset_id: string; vahan_dataset_version: number; gis_analysis_id: string; gis_analysis_version: number
  budget_scenario_id: number; cost_assumption_version: number; generated_at: string; generated_by: string
  status: 'draft' | 'final' | 'archived'; pdf_sha256: string
}
export type ReportContext = {
  project: { name: string; region: string; budget: string; objective: string; target_year: number; revision: number }
  vahan: { version: number | string; status: string; source: string; registrations: number; dataset_id: string }
  gis: { version: number | string; known_chargers: number; high_gap_cells: number; gap_cells: number }
  candidates: { id: string; name: string; score: number; capex: string; status: string }[]
  budget: { scenario_id: number | string; scenario_name: string; funded_count: number; capex: string; annual_opex: string; remaining: string; cost_assumption_version: number | string }
  impact: { high_gap_baseline: number; high_gap_near_funded: number; portfolio_benefit: number | null }
  officer: { remarks: ReportRemarks }
  editorial: ReportEdits
}
export type ReportPreview = { ready: boolean; missing: string[]; report: ReportContext | null }

const root = (projectId: number) => `/api/v1/projects/${projectId}/reports`
const json = (value: unknown): RequestInit => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) })
export const previewReport = (projectId: number, scenarioId?: number, gisVersion?: number) => {
  const query = new URLSearchParams()
  if (scenarioId) query.set('scenario_id', String(scenarioId))
  if (gisVersion) query.set('gis_version', String(gisVersion))
  return privateRequest<ReportPreview>(`${root(projectId)}/preview${query.size ? `?${query}` : ''}`)
}
async function reportAuthHeaders(): Promise<Record<string, string>> {
  if (authMode === 'demo') {
    const user = getCurrentUser()
    if (!user) throw new Error('Sign in is required.')
    return { 'X-Demo-User-ID': user.id }
  }
  return { Authorization: `Bearer ${await idToken()}` }
}
export async function previewReportPdf(projectId: number, scenarioId: number, gisVersion: number,
                                       remarks: ReportRemarks, edits: ReportEdits): Promise<{ pdf: Blob; fingerprint: string }> {
  const response = await fetch(`${API_BASE}${root(projectId)}/preview/pdf`, {
    method: 'POST', cache: 'no-store',
    headers: { ...await reportAuthHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ scenario_id: scenarioId || null, gis_version: gisVersion || null, remarks, edits }),
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : 'Could not preview the report PDF.')
  }
  const fingerprint = response.headers.get('X-Report-Data-Fingerprint')
  if (!fingerprint) throw new Error('The report preview could not be verified. Try again.')
  return { pdf: await response.blob(), fingerprint }
}
export const listReports = (projectId: number) => privateRequest<ReportMetadata[]>(root(projectId))
export const generateReport = (projectId: number, scenarioId: number, gisVersion: number, remarks: ReportRemarks, edits: ReportEdits, reviewedFingerprint: string) =>
  privateRequest<ReportMetadata>(root(projectId), { method: 'POST', ...json({ scenario_id: scenarioId, gis_version: gisVersion, remarks, edits, reviewed_fingerprint: reviewedFingerprint }) })
export const finalizeReport = (projectId: number, reportId: number) =>
  privateRequest<ReportMetadata>(`${root(projectId)}/${reportId}/finalize`, { method: 'POST' })
export const archiveReport = (projectId: number, reportId: number) =>
  privateRequest<ReportMetadata>(`${root(projectId)}/${reportId}/archive`, { method: 'POST' })
export async function downloadReport(projectId: number, report: ReportMetadata): Promise<void> {
  const headers = await reportAuthHeaders()
  const response = await fetch(`${API_BASE}${root(projectId)}/${report.id}/download`, { headers, cache: 'no-store' })
  if (!response.ok) throw new Error(`Could not download ${report.report_id}.`)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = `project-${projectId}-${report.report_id}.pdf`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
