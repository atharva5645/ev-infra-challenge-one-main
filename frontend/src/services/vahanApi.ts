import { privateRequest } from './auth'

export type VahanDataset = {
  dataset_id: string; version_number: number; source_name: string; source_type: string
  verification_status: string; date_start: string; date_end: string
  extraction_date: string | null; created_at: string; original_filename: string | null; notes: string | null
  active: boolean; status_badge: string; quality_summary: VahanQuality
}
export type VahanQuality = {
  row_count: number; months_represented: number; total_months_in_range: number
  missing_months: string[]; partial_years: number[]; unknown_vehicle_classes: number; warnings: string[]
}
export type VahanSummary = {
  dataset: VahanDataset | null; dataset_status: string
  annual_registrations: { year: number; registrations: number; months_recorded: number; complete_year: boolean; growth_rate_pct: number | null }[]
  monthly_registrations: { year: number; month: number; registrations: number }[]
  vehicle_categories: Record<string, number>; recorded_ev_registrations: number | null
  current_active_ev_population: null; current_active_ev_population_note: string
  data_quality: VahanQuality | null; methodology: string
}
export type VahanPreview = {
  filename: string; valid: boolean; errors: string[]; column_mapping: Record<string, string>
  preview: Record<string, string | number | null>[]; quality: VahanQuality
}
const path = (projectId: number) => `/api/v1/projects/${projectId}/vahan`
export const listVahanDatasets = (projectId: number) => privateRequest<VahanDataset[]>(`${path(projectId)}/datasets`)
export const getVahanSummary = (projectId: number) => privateRequest<VahanSummary>(`${path(projectId)}/summary`)
export const previewVahan = (projectId: number, file: File) => {
  const form = new FormData(); form.append('file', file)
  return privateRequest<VahanPreview>(`${path(projectId)}/preview`, { method: 'POST', body: form })
}
export const importVahan = (projectId: number, file: File, metadata: { source_name: string; source_type: string; extraction_date: string; notes: string }) => {
  const form = new FormData(); form.append('file', file)
  Object.entries(metadata).forEach(([key, value]) => form.append(key, value))
  return privateRequest<VahanDataset>(`${path(projectId)}/import`, { method: 'POST', body: form })
}
export const selectVahanDataset = (projectId: number, dataset_id: string) =>
  privateRequest<VahanDataset>(`${path(projectId)}/active-dataset`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ dataset_id }),
  })
