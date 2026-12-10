import { useEffect, useState } from 'react'
import { ArrowRight, MapPinned } from 'lucide-react'
import { getAssumptions, getBudget, getScenarios, optimizeBudget, saveScenario, saveSite, selectSite, updateAssumption, type Assumption, type BudgetData, type BudgetSite, type ChargerLine, type OptimizeResult, type Scenario } from '../services/budgetApi'
import './projectBudget.css'

const money = (paise: number) => `₹${(paise / 100).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
const codes = ['AC_7_4KW', 'AC_22KW', 'DC_30KW', 'DC_60KW', 'DC_120KW']

export default function ProjectBudget({ projectId, canEdit, onGoToGis }: { projectId: number; canEdit: boolean; onGoToGis: () => void }) {
  const [data, setData] = useState<BudgetData | null>(null)
  const [assumptions, setAssumptions] = useState<Assumption[]>([])
  const [version, setVersion] = useState(0)
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [result, setResult] = useState<OptimizeResult | null>(null)
  const [scenarioBudget, setScenarioBudget] = useState(0)
  const [scenarioName, setScenarioName] = useState('')
  const [opened, setOpened] = useState<string | null>(null)
  const [chargers, setChargers] = useState<ChargerLine[]>([{ type: 'AC_22KW', quantity: 1 }])
  const [contingency, setContingency] = useState(10)
  const [land, setLand] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [editingItem, setEditingItem] = useState<string | null>(null)
  const [price, setPrice] = useState('')
  const [source, setSource] = useState('')
  const [reference, setReference] = useState('')
  const [verification, setVerification] = useState('planning_assumption')

  useEffect(() => {
    let live = true
    Promise.all([getBudget(projectId), getAssumptions(projectId), getScenarios(projectId)]).then(([budget, costs, saved]) => {
      if (!live) return
      setData(budget); setScenarioBudget(budget.budget_paise); setAssumptions(costs.items)
      setVersion(costs.version); setScenarios(saved)
    }).catch((reason: Error) => { if (live) setError(reason.message) })
    return () => { live = false }
  }, [projectId])

  useEffect(() => {
    if (!data) return
    let live = true
    const timer = window.setTimeout(() => {
      void optimizeBudget(projectId, scenarioBudget).then((next) => { if (live) setResult(next) })
        .catch((reason: Error) => { if (live) setError(reason.message) })
    }, 300)
    return () => { live = false; window.clearTimeout(timer) }
  }, [projectId, scenarioBudget, data])

  function open(site: BudgetSite) {
    setOpened(site.candidate_id === opened ? null : site.candidate_id)
    setChargers(site.plan?.chargers || [{ type: 'AC_22KW', quantity: 1 }])
    setContingency(site.plan?.contingency_percent ?? 10)
    setLand(site.plan?.land_cost_paise == null ? '' : String(site.plan.land_cost_paise / 100))
  }

  async function act(action: () => Promise<void>) {
    setBusy(true); setError('')
    try { await action() } catch (reason) { setError(reason instanceof Error ? reason.message : 'Request failed.') }
    finally { setBusy(false) }
  }

  async function save(site: BudgetSite) {
    await act(async () => {
      const landPaise = land.trim() === '' ? null : Math.round(Number(land) * 100)
      if (landPaise !== null && (!Number.isSafeInteger(landPaise) || landPaise < 0)) throw new Error('Enter a valid land estimate in INR.')
      const updated = await saveSite(projectId, site.candidate_id, { chargers, contingency_percent: contingency,
        land_cost_paise: landPaise, included: site.plan?.included ?? false })
      setData(updated); setResult(null); setOpened(null)
    })
  }

  async function toggle(site: BudgetSite) {
    if (!site.plan) return
    await act(async () => { setData(await selectSite(projectId, site.candidate_id, !site.plan!.included)); setResult(null) })
  }

  async function optimize() {
    await act(async () => setResult(await optimizeBudget(projectId, scenarioBudget)))
  }

  async function saveCurrentScenario() {
    await act(async () => {
      if (!scenarioName.trim()) throw new Error('Enter a scenario name.')
      const saved = await saveScenario(projectId, scenarioName.trim(), scenarioBudget)
      setScenarios((current) => [saved, ...current]); setResult(saved.result); setScenarioName('')
    })
  }

  async function changeAssumption(item: Assumption) {
    await act(async () => {
      const paise = Math.round(Number(price) * 100)
      if (!Number.isSafeInteger(paise) || paise < 0 || !source.trim()) throw new Error('Enter a valid price and source.')
      await updateAssumption(projectId, { item_code: item.item_code, unit_cost_paise: paise, source: source.trim(),
        source_reference: reference.trim() || null, verification_status: verification, notes: item.notes })
      const latest = await getAssumptions(projectId)
      setAssumptions(latest.items); setVersion(latest.version); setEditingItem(null)
    })
  }

  if (!data) return <section className="private-section"><h2>Budget planning</h2>{error ? <p role="alert" className="private-error">{error}</p> : <p>Loading budget…</p>}</section>
  const sliderMin = Math.max(0, Math.floor(data.budget_paise / 4 / 10000000) * 10000000)
  const sliderMax = Math.max(100000000, Math.ceil(data.budget_paise * 2 / 10000000) * 10000000)
  return <section className="private-section project-budget" aria-labelledby="budget-title">
    <div className="project-budget-heading"><div><h2 id="budget-title">Budget planning</h2><p>Estimate sites, choose a portfolio, and compare funding scenarios.</p></div></div>
    {error && <p role="alert" className="private-error">{error}</p>}
    <div className="project-budget-metrics">
      <div><span>Project budget</span><strong>{money(data.budget_paise)}</strong></div>
      <div><span>Selected CAPEX</span><strong>{money(data.selected_capex_paise)}</strong></div>
      <div className={data.budget_exceeded_paise ? 'over' : ''}><span>{data.budget_exceeded_paise ? 'Over budget' : 'Remaining'}</span><strong>{money(Math.abs(data.budget_remaining_paise))}</strong></div>
    </div>
    <div className="project-budget-secondary"><span><strong>{data.shortlisted_site_count}</strong> eligible sites</span><span><strong>{data.funded_site_count}</strong> included in plan</span><span><strong>{money(data.annual_opex_paise)}</strong> estimated annual OPEX</span></div>
    <div className="project-budget-block"><div className="project-budget-block-head"><h3>Planning sites</h3>{data.sites.length > 0 && <span>{data.unconfigured_site_count} awaiting a cost estimate</span>}</div>
      {data.sites.length === 0 ? <div className="project-budget-empty"><span className="project-budget-empty-icon"><MapPinned size={24} aria-hidden="true" /></span><div><h4>No sites ready for budgeting</h4><p>Shortlist a site in GIS analysis, or add an active manual candidate. It will appear here for costing.</p><button type="button" onClick={onGoToGis}>Review GIS candidates <ArrowRight size={16} aria-hidden="true" /></button></div></div> :
      <div className="project-budget-table-wrap"><table className="project-budget-table"><thead><tr><th>Candidate</th><th>Score</th><th>Configuration</th><th>CAPEX</th><th>Annual OPEX</th><th>Include</th><th></th></tr></thead><tbody>{data.sites.map((site) => <tr key={site.candidate_id}>
        <td><strong>{site.name}</strong><small>{site.candidate_id} · Field verification required</small></td>
        <td>{Math.round(site.suitability_score)}</td>
        <td>{site.plan?.chargers.map((line) => `${line.quantity} × ${line.type.replace(/_/g, ' ')}`).join(', ') || 'Not configured'}</td>
        <td>{site.plan ? money(site.plan.estimate.total_capex_paise) : '—'}</td>
        <td>{site.plan ? `${money(site.plan.estimate.annual_opex_paise)}/yr` : '—'}</td>
        <td><input type="checkbox" aria-label={`Include ${site.name} in plan`} disabled={!canEdit || busy || !site.plan} checked={site.plan?.included || false} onChange={() => void toggle(site)} /></td>
        <td><button type="button" onClick={() => open(site)}>{opened === site.candidate_id ? 'Close' : 'Configure'}</button></td>
      </tr>)} </tbody></table></div>}
      {data.sites.filter((site) => site.candidate_id === opened).map((site) => <div className="project-budget-detail" key={site.candidate_id}><h4>{site.name}</h4><p>Planning estimate · Grid feasibility, land and site survey still required.</p>
        {chargers.map((line, index) => <div className="project-budget-config" key={index}><select aria-label="Charger type" disabled={!canEdit} value={line.type} onChange={(event) => setChargers(chargers.map((item, i) => i === index ? { ...item, type: event.target.value } : item))}>{codes.map((code) => <option key={code} value={code}>{code.replace(/_/g, ' ')}</option>)}</select><input aria-label="Quantity" type="number" min="1" max="100" disabled={!canEdit} value={line.quantity} onChange={(event) => setChargers(chargers.map((item, i) => i === index ? { ...item, quantity: Number(event.target.value) } : item))} />{canEdit && <button type="button" disabled={chargers.length === 1} onClick={() => setChargers(chargers.filter((_, i) => i !== index))}>Remove</button>}</div>)}
        {canEdit && <button type="button" onClick={() => setChargers([...chargers, { type: 'AC_22KW', quantity: 1 }])}>Add charger type</button>}
        <div className="project-budget-config"><label>Contingency %<input disabled={!canEdit} type="number" min="0" max="50" value={contingency} onChange={(event) => setContingency(Number(event.target.value))} /></label><label>Land / lease estimate (₹, optional)<input disabled={!canEdit} inputMode="decimal" value={land} onChange={(event) => setLand(event.target.value)} placeholder="Not included — verification required" /></label></div>
        {site.plan && <><div className="project-budget-totals"><span>Initial CAPEX <strong>{money(site.plan.estimate.total_capex_paise)}</strong></span><span>Annual OPEX <strong>{money(site.plan.estimate.annual_opex_paise)}</strong></span></div><details className="project-budget-cost-details"><summary>Cost breakdown and assumptions</summary><div className="project-budget-breakdown"><span>Equipment {money(site.plan.estimate.equipment_cost_paise)}</span><span>Electrical {money(site.plan.estimate.electrical_cost_paise)}</span><span>Civil {money(site.plan.estimate.civil_cost_paise)}</span><span>Installation {money(site.plan.estimate.installation_cost_paise)}</span><span>Software {money(site.plan.estimate.software_cost_paise)}</span><span>Land {site.plan.estimate.land_cost_paise == null ? 'Not included' : money(site.plan.estimate.land_cost_paise)}</span><span>Contingency {money(site.plan.estimate.contingency_cost_paise)}</span><small>Calculated with cost assumptions v{site.plan.assumption_version}. Prices require verification.</small></div><ul>{site.plan.estimate.lines.map((line, index) => <li key={`${line.item_code}-${index}`}>{line.item_code.replace(/_/g, ' ')} · {line.quantity} × {money(line.unit_cost_paise)} = {money(line.subtotal_paise)}</li>)}</ul></details></>}
        {canEdit && <button type="button" className="private-primary" disabled={busy} onClick={() => void save(site)}>{site.plan && site.plan.assumption_version < version ? 'Recalculate using latest assumptions' : 'Save site estimate'}</button>}
      </div>)}
    </div>
    {data.sites.length > 0 && <div className="project-budget-block"><div className="project-budget-block-head"><h3>Portfolio scenario</h3><span>Uses saved site estimates</span></div>
      <label className="project-budget-slider">Scenario budget <strong>{money(scenarioBudget)}</strong><input type="range" min={sliderMin} max={sliderMax} step="10000000" value={scenarioBudget} onChange={(event) => setScenarioBudget(Number(event.target.value))} /></label>
      <div className="project-budget-actions"><button type="button" className="private-primary" disabled={busy} onClick={() => void optimize()}>Optimize portfolio</button>{canEdit && <><input aria-label="Scenario name" placeholder="Scenario name" maxLength={160} value={scenarioName} onChange={(event) => setScenarioName(event.target.value)} /><button type="button" disabled={busy || !scenarioName.trim()} onClick={() => void saveCurrentScenario()}>Save scenario</button></>}</div>
      {result && <div className="project-budget-result"><div><strong>{result.funded_site_count} funded sites</strong><span>CAPEX {money(result.total_capex_paise)} · Annual OPEX {money(result.annual_opex_paise)} · Remaining {money(result.budget_remaining_paise)}</span></div>{result.unconfigured_site_count > 0 && <p>{result.unconfigured_site_count} sites need an estimate before optimization can consider them.</p>}<details className="project-budget-result-details"><summary>Selected sites and ranking method</summary><ol>{result.selected_sites.map((site) => <li key={site.candidate_id}><strong>{site.name}</strong> · {site.reason}</li>)}</ol><small>{result.method}</small></details></div>}
      {scenarios.length > 0 && <div className="project-budget-table-wrap"><table className="project-budget-table"><thead><tr><th>Saved scenario</th><th>Budget</th><th>Funded</th><th>CAPEX</th><th>Annual OPEX</th><th>Remaining</th><th>Benefit</th></tr></thead><tbody>{scenarios.map((scenario) => <tr key={scenario.id}><td>{scenario.name}</td><td>{money(scenario.budget_paise)}</td><td>{scenario.result.funded_site_count}</td><td>{money(scenario.result.total_capex_paise)}</td><td>{money(scenario.result.annual_opex_paise)}</td><td>{money(scenario.result.budget_remaining_paise)}</td><td>{scenario.result.portfolio_benefit.toFixed(1)}</td></tr>)}</tbody></table></div>}
    </div>}
    <details className="project-budget-block project-budget-assumptions"><summary>Cost assumptions · version {version}</summary><p>Editable demonstration planning allowances. A change creates a new version; existing site estimates stay as saved until recalculated.</p><div className="project-budget-table-wrap"><table className="project-budget-table"><thead><tr><th>Item</th><th>Unit cost</th><th>Source</th><th>Status</th><th>Updated</th><th></th></tr></thead><tbody>{assumptions.map((item) => <tr key={item.item_code}><td>{item.name}<small>{item.unit}</small></td><td>{money(item.unit_cost_paise)}</td><td>{item.source}</td><td>{item.verification_status.replace(/_/g, ' ')}</td><td>{new Date(item.updated_at).toLocaleDateString('en-IN')}</td><td>{canEdit && <button type="button" onClick={() => { setEditingItem(item.item_code); setPrice(String(item.unit_cost_paise / 100)); setSource(item.source); setReference(item.source_reference || ''); setVerification(item.verification_status) }}>Edit</button>}</td></tr>)}</tbody></table></div>
      {editingItem && <div className="project-budget-config"><label>Unit cost (INR)<input inputMode="decimal" value={price} onChange={(event) => setPrice(event.target.value)} /></label><label>Source<input value={source} onChange={(event) => setSource(event.target.value)} /></label><label>Reference or URL<input value={reference} onChange={(event) => setReference(event.target.value)} /></label><label>Verification<select value={verification} onChange={(event) => setVerification(event.target.value)}><option value="planning_assumption">Planning assumption</option><option value="unverified">Unverified</option><option value="supplier_quote">Supplier quote</option><option value="government_reference">Government reference</option><option value="verified">Verified</option></select></label><button type="button" disabled={busy} onClick={() => { const item = assumptions.find((row) => row.item_code === editingItem); if (item) void changeAssumption(item) }}>Save new version</button><button type="button" onClick={() => setEditingItem(null)}>Cancel</button></div>}</details>
  </section>
}
