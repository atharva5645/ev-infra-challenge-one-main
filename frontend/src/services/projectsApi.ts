import { privateRequest } from './auth'

export type ProjectSettings = {
  map: { view_mode: '2d' | '3d'; basemap: 'street' | 'satellite'; focus: 'project' | 'sites'; layers: {
    boundary: boolean; districts: boolean; chargers: boolean; borderChargers: boolean
    gaps: boolean; roads: boolean; candidates: boolean; pois: boolean
  } }
  analysis: { resolution: 5 | 6 | 7; gap_weights: Record<string, number>; site_weights: Record<string, number> }
  budget_weights: { suitability: number; gap: number; demand: number; road: number }
}

export type Project = {
  id: number; project_code: string; name: string; geography_type: string
  state: string; district: string | null; geography_reference: string | null
  planning_boundary_geojson: GeoJSON.Polygon | null
  settings: ProjectSettings
  objective: string; target_year: number; budget_paise: number; status: string
  owner_officer_id: number; revision: number; created_at: string; updated_at: string
  access: string
}
export type ProjectInput = Pick<Project,
  'name' | 'geography_type' | 'state' | 'district' | 'geography_reference' |
  'objective' | 'target_year' | 'budget_paise'>

export const MIN_PROJECT_BUDGET_INR = 1_500_000
const MIN_PROJECT_BUDGET_PAISE = BigInt(MIN_PROJECT_BUDGET_INR) * 100n

/** Parse an INR budget string into integer paise, enforcing the 15 lakh minimum. */
export function parseProjectBudgetPaise(raw: string): number {
  const trimmed = raw.trim()
  if (!/^\d+(\.\d{1,2})?$/.test(trimmed)) {
    throw new Error('Enter a valid INR amount with at most two decimal places.')
  }
  const [whole, fraction = ''] = trimmed.split('.')
  const paise = BigInt(whole) * 100n + BigInt((fraction + '00').slice(0, 2))
  if (paise < MIN_PROJECT_BUDGET_PAISE) {
    throw new Error('Minimum planning budget is ₹15,00,000 (15 lakh INR).')
  }
  if (paise > BigInt(Number.MAX_SAFE_INTEGER)) {
    throw new Error('Budget exceeds the supported amount.')
  }
  return Number(paise)
}

const json = (body: unknown): RequestInit => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const listProjects = () => privateRequest<Project[]>('/api/v1/projects')
export const getProject = (id: number) => privateRequest<Project>(`/api/v1/projects/${id}`)
export const createProject = (input: ProjectInput) => privateRequest<Project>('/api/v1/projects', { method: 'POST', ...json(input) })
export const updateProject = (id: number, input: Partial<ProjectInput> & { status?: string; revision: number }) =>
  privateRequest<Project>(`/api/v1/projects/${id}`, { method: 'PATCH', ...json(input) })
export const updateProjectSettings = (id: number, revision: number, settings: ProjectSettings) =>
  privateRequest<Project>(`/api/v1/projects/${id}/settings`, { method: 'PATCH', ...json({ revision, settings }) })
export const deleteProject = (id: number) =>
  privateRequest<{ id: number }>(`/api/v1/projects/${id}`, { method: 'DELETE' })
export const getProjectStateBoundary = (id: number) =>
  privateRequest<GeoJSON.FeatureCollection>(`/api/v1/projects/${id}/gis/state-boundary`)
export const saveProjectPlanningBoundary = (id: number, geometry: GeoJSON.Polygon) =>
  privateRequest<Project>(`/api/v1/projects/${id}/gis/planning-boundary`, { method: 'PUT', ...json({ geometry }) })

export type ProjectMember = { officer_id: number; name: string; email: string; project_role: 'viewer' | 'editor'; created_at: string }
export const listProjectMembers = (id: number) => privateRequest<ProjectMember[]>(`/api/v1/projects/${id}/members`)
export const inviteProjectMember = (id: number, email: string, project_role: 'viewer' | 'editor') =>
  privateRequest<ProjectMember>(`/api/v1/projects/${id}/members`, { method: 'POST', ...json({ email, project_role }) })
export const changeProjectMemberRole = (id: number, officerId: number, project_role: 'viewer' | 'editor') =>
  privateRequest<ProjectMember>(`/api/v1/projects/${id}/members/${officerId}`, { method: 'PATCH', ...json({ project_role }) })
export const revokeProjectMember = (id: number, officerId: number) =>
  privateRequest<{ officer_id: number }>(`/api/v1/projects/${id}/members/${officerId}`, { method: 'DELETE' })

export const listOfficers = () => privateRequest<import('./auth').Officer[]>('/api/v1/admin/officers')
export const approveOfficer = (id: number, approval_status: string) =>
  privateRequest<import('./auth').Officer>(`/api/v1/admin/officers/${id}/approval`, { method: 'PATCH', ...json({ approval_status }) })
export const addMember = (projectId: number, officer_id: number, project_role: 'viewer' | 'editor') =>
  privateRequest(`/api/v1/admin/projects/${projectId}/members`, { method: 'POST', ...json({ officer_id, project_role }) })
export const removeMember = (projectId: number, officerId: number) =>
  privateRequest(`/api/v1/admin/projects/${projectId}/members/${officerId}`, { method: 'DELETE' })
