import { privateRequest } from './auth'

export type ChargerLine = { type: string; quantity: number }
export type SiteInput = { chargers: ChargerLine[]; contingency_percent: number; land_cost_paise: number | null }
export type Estimate = {
  assumption_version?: number; equipment_cost_paise: number; electrical_cost_paise: number
  lines: { item_code: string; category: string; quantity: number; unit_cost_paise: number; subtotal_paise: number }[]
  civil_cost_paise: number; installation_cost_paise: number; software_cost_paise: number
  land_cost_paise: number | null; contingency_cost_paise: number; total_capex_paise: number
  annual_opex_paise: number; planning_confidence: string; pending_verification: string[]
}
export type BudgetSite = {
  candidate_id: string; name: string; suitability_score: number; benefit_score: number
  verification_status: string; source_type: string
  plan: null | SiteInput & { assumption_version: number; estimate: Estimate; included: boolean }
}
export type BudgetData = {
  budget_paise: number; sites: BudgetSite[]; shortlisted_site_count: number
  funded_site_count: number; selected_capex_paise: number; annual_opex_paise: number
  budget_remaining_paise: number; budget_exceeded_paise: number; unconfigured_site_count: number
}
export type Assumption = { item_code: string; category: string; name: string; unit: string; unit_cost_paise: number
  source: string; source_reference: string | null; verification_status: string; updated_at: string; version: number; notes: string | null }
export type OptimizeResult = { budget_paise: number; selected_sites: (BudgetSite & { portfolio_benefit: number; reason: string })[]
  funded_site_count: number; total_capex_paise: number; annual_opex_paise: number; budget_remaining_paise: number
  portfolio_benefit: number; method: string; unconfigured_site_count: number }
export type Scenario = { id: number; name: string; budget_paise: number; result: OptimizeResult; created_at: string }
const json = (body: unknown): RequestInit => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
const root = (id: number) => `/api/v1/projects/${id}/budget`
export const getBudget = (id: number) => privateRequest<BudgetData>(root(id))
export const getAssumptions = (id: number) => privateRequest<{ version: number; items: Assumption[] }>(`${root(id)}/assumptions`)
export const updateAssumption = (id: number, item: Pick<Assumption, 'item_code' | 'unit_cost_paise' | 'source' | 'source_reference' | 'verification_status' | 'notes'>) =>
  privateRequest<{ version: number }>(`${root(id)}/assumptions`, { method: 'PATCH', ...json(item) })
export const estimateSite = (id: number, candidate: string, input: SiteInput) =>
  privateRequest<Estimate>(`${root(id)}/sites/${encodeURIComponent(candidate)}/estimate`, { method: 'POST', ...json(input) })
export const saveSite = (id: number, candidate: string, input: SiteInput & { included: boolean }) =>
  privateRequest<BudgetData>(`${root(id)}/sites/${encodeURIComponent(candidate)}`, { method: 'PATCH', ...json(input) })
export const selectSite = (id: number, candidate: string, included: boolean) =>
  privateRequest<BudgetData>(`${root(id)}/sites/${encodeURIComponent(candidate)}/selection?included=${included}`, { method: 'PATCH' })
export const optimizeBudget = (id: number, budget_paise: number) =>
  privateRequest<OptimizeResult>(`${root(id)}/optimize`, { method: 'POST', ...json({ budget_paise }) })
export const getScenarios = (id: number) => privateRequest<Scenario[]>(`${root(id)}/scenarios`)
export const saveScenario = (id: number, name: string, budget_paise: number) =>
  privateRequest<Scenario>(`${root(id)}/scenarios`, { method: 'POST', ...json({ name, budget_paise }) })
