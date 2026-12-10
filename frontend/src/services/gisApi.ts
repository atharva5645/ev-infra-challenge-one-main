import { privateRequest } from './auth'

export type GisAnalysis = {
  analysis_id: string; version_number: number; project_id: number; vahan_dataset_id: string | null
  boundary_shape_id: string; boundary_source_version: string; charger_snapshot_date: string
  osm_snapshot_at: string; algorithm_version: string; created_at: string
  gap_weights: Record<string, number>; site_weights: Record<string, number>
  source_metadata: {
    boundary: Record<string, string>; osm: Record<string, string | number | number[]>
    charger_directory: Record<string, string | number>; vahan: Record<string, string | number | null>
    data_status: string; methodology: string; poi_snapshot_id?: number | null
    candidate_refreshed_at?: string; candidate_generation?: GisCandidateGeneration
  }
  summary: { existing_known_chargers: number; nearby_border_chargers?: number; gap_cells: number; high_priority_cells: number
    candidate_pois_analyzed: number; candidate_locations: number; road_segments: number; mapped_pois: number; warnings: string[] }
}
export type GisCell = {
  cell_id: string; center_lat: number; center_lon: number; geometry: GeoJSON.Geometry
  existing_charger_count: number; nearest_charger_distance_km: number | null
  road_access_score: number; poi_activity_score: number; estimated_demand_score: number
  coverage_gap_score: number; candidate_priority_score: number
}
export type GisCandidate = {
  candidate_id: string; name: string; latitude: number; longitude: number
  source_type: string; source_object_id: string | null; poi_type: string
  road_access_score: number; activity_score: number; demand_score: number
  coverage_gap_score: number; separation_score: number; suitability_score: number
  nearest_charger_distance_km: number | null; recommendation_status: string
  snapshot_id: number | null; source_retrieved_at: string | null; source_last_seen_at: string | null; is_active: boolean
  verification_status: string; planning_notes: string | null; reasons: string[]
  pending_verification: string[]; analysis_id: number
}
export type GisLayers = {
  boundary: GeoJSON.FeatureCollection & { metadata?: Record<string, string> }
  district_boundaries: GeoJSON.FeatureCollection
  chargers: { id: string; name: string; latitude: number; longitude: number; source: string; state?: string | null; district?: string | null; address?: string | null }[]
  nearby_chargers: { id: string; name: string; latitude: number; longitude: number; source: string; state?: string | null; district?: string | null; address?: string | null; distance_to_boundary_km: number }[]
  border_context_km: number
  roads: { osm_id: string; highway: string; name: string | null; ref: string | null; geometry: GeoJSON.Geometry }[]
  pois: { osm_id: string; latitude: number; longitude: number; name: string | null; amenity: string | null; shop: string | null; railway: string | null; highway: string | null }[]
  osm_metadata: Record<string, string | number | number[]> | null; data_status: string
  analysis_geography_matches_project?: boolean
}
export type GisGeography = { name: string; districts: string[] }
export type GisCandidateGeneration = { poi_source_status: string; poi_feature_count: number
  candidate_generation_status: string; candidate_count: number; message: string }
export type GisSourceStatus = {
  boundary: { status: string; name: string; shape_id: string }
  known_chargers: { status: string; count: number; snapshot_date: string | null }
  osm_pois: { status: string; feature_count: number; retrieved_at: string | null; snapshot_id: number | null }
  candidates: { status: string; count: number; message: string; last_updated_at: string | null }
}
export type GisRefreshResult = GisCandidateGeneration & { snapshot_id: number | null; retrieved_at: string | null
  shortlisted_preserved: number; manual_preserved: number; stale_count: number }
const base = (id: number) => `/api/v1/projects/${id}`
const json = (value: unknown): RequestInit => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) })
const versionQuery = (version?: number) => version ? `?version=${version}` : ''
export const getGisAnalyses = (id: number) => privateRequest<GisAnalysis[]>(`${base(id)}/gis/analyses`)
export const getGisGeographies = () => privateRequest<GisGeography[]>('/api/v1/gis/geographies')
export const getGisAnalysis = (id: number, version?: number) => privateRequest<GisAnalysis | null>(`${base(id)}/gis/analysis${versionQuery(version)}`)
export const runGisAnalysis = (id: number) => privateRequest<GisAnalysis>(`${base(id)}/gis/analyze`, { method: 'POST', ...json({}) })
export const getGisGaps = (id: number, version?: number) => privateRequest<{ analysis: GisAnalysis | null; cells: GisCell[] }>(`${base(id)}/gis/gaps${versionQuery(version)}`)
export const getGisLayers = (id: number, version?: number) => privateRequest<GisLayers>(`${base(id)}/gis/layers${versionQuery(version)}`)
export const getGisCandidates = (id: number, version?: number) => privateRequest<{ analysis: GisAnalysis | null; candidates: GisCandidate[] }>(`${base(id)}/candidates${versionQuery(version)}`)
export const getGisSourceStatus = (id: number) => privateRequest<GisSourceStatus>(`${base(id)}/gis/source-status`)
export const refreshGisCandidates = (id: number) => privateRequest<GisRefreshResult>(`${base(id)}/gis/candidates/refresh`, { method: 'POST' })
export const updateGisCandidate = (id: number, candidateId: string, value: { recommendation_status: string; planning_notes?: string | null }) =>
  privateRequest<GisCandidate>(`${base(id)}/candidates/${encodeURIComponent(candidateId)}`, { method: 'PATCH', ...json(value) })
export const deleteManualGisCandidate = (id: number, candidateId: string) =>
  privateRequest<{ candidate_id: string }>(`${base(id)}/candidates/${encodeURIComponent(candidateId)}`, { method: 'DELETE' })
export const addManualGisCandidate = (id: number, value: { name: string; latitude: number; longitude: number; planning_notes?: string }) =>
  privateRequest<GisCandidate>(`${base(id)}/candidates/manual`, { method: 'POST', ...json(value) })
