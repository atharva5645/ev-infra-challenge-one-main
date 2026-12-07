import { privateRequest } from './auth'

export type Project = {
  id: number; project_code: string; name: string; geography_type: string
  state: string; district: string | null; geography_reference: string | null
  objective: string; target_year: number; budget_paise: number; status: string
  owner_officer_id: number; revision: number; created_at: string; updated_at: string
  access: string
}
export type ProjectInput = Pick<Project,
  'name' | 'geography_type' | 'state' | 'district' | 'geography_reference' |
  'objective' | 'target_year' | 'budget_paise'>

const json = (body: unknown): RequestInit => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const listProjects = () => privateRequest<Project[]>('/api/v1/projects')
export const getProject = (id: number) => privateRequest<Project>(`/api/v1/projects/${id}`)
export const createProject = (input: ProjectInput) => privateRequest<Project>('/api/v1/projects', { method: 'POST', ...json(input) })
export const updateProject = (id: number, input: Partial<ProjectInput> & { status?: string; revision: number }) =>
  privateRequest<Project>(`/api/v1/projects/${id}`, { method: 'PATCH', ...json(input) })
export const deleteProject = (id: number) =>
  privateRequest<{ id: number }>(`/api/v1/projects/${id}`, { method: 'DELETE' })

export const listOfficers = () => privateRequest<import('./auth').Officer[]>('/api/v1/admin/officers')
export const approveOfficer = (id: number, approval_status: string) =>
  privateRequest<import('./auth').Officer>(`/api/v1/admin/officers/${id}/approval`, { method: 'PATCH', ...json({ approval_status }) })
export const addMember = (projectId: number, officer_id: number, project_role: 'viewer' | 'editor') =>
  privateRequest(`/api/v1/admin/projects/${projectId}/members`, { method: 'POST', ...json({ officer_id, project_role }) })
export const removeMember = (projectId: number, officerId: number) =>
  privateRequest(`/api/v1/admin/projects/${projectId}/members/${officerId}`, { method: 'DELETE' })
