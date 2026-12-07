import { useState } from 'react'

const inr = (amount: number) => `₹${Math.round(amount).toLocaleString('en-IN')}`
export const DEFAULT_AC_STATION_COST_INR = 1_500_000
export const DEFAULT_DC_STATION_COST_INR = 3_500_000

export default function NearbyCostEstimate({ candidateCount, budgetInr }: { candidateCount: number; budgetInr: number }) {
  const [requestedSites, setRequestedSites] = useState<number | null>(null)
  const [acShare, setAcShare] = useState(70)
  const [acCost, setAcCost] = useState(String(DEFAULT_AC_STATION_COST_INR))
  const [dcCost, setDcCost] = useState(String(DEFAULT_DC_STATION_COST_INR))
  const [siteAllowance, setSiteAllowance] = useState('0')

  if (candidateCount === 0) return <p className="project-gis-cost-unavailable">A site cost scenario becomes available when this radius contains an active planning candidate.</p>

  const sites = Math.min(candidateCount, Math.max(0, requestedSites ?? candidateCount))
  const acStations = Math.round(sites * acShare / 100)
  const dcStations = sites - acStations
  const costs = [acCost, dcCost, siteAllowance].map((value) => value.trim() === '' ? NaN : Number(value))
  const valid = costs.every((value) => Number.isFinite(value) && value >= 0 && value <= 10_000_000_000)
  const total = valid ? acStations * costs[0] + dcStations * costs[1] + sites * costs[2] : null

  return <details className="project-gis-cost">
    <summary>Estimate installation cost <span>Editable scenario for nearby candidates</span></summary>
    <p className="project-gis-cost-note">Assumes one new station per selected candidate location. The cost defaults match the app’s Budget Optimizer and are illustrative, not vendor quotes.</p>
    <div className="project-gis-cost-fields">
      <label>Candidate locations to plan
        <input type="number" min="0" max={candidateCount} step="1" value={sites}
          onChange={(event) => setRequestedSites(Math.max(0, Math.floor(Number(event.target.value) || 0)))} />
        <small>Maximum {candidateCount} in this radius</small>
      </label>
      <label>AC share <span>{acShare}% AC · {100 - acShare}% DC</span>
        <input type="range" min="0" max="100" step="5" value={acShare} onChange={(event) => setAcShare(Number(event.target.value))} />
      </label>
      <label>AC cost per station (₹)
        <input type="number" min="0" max="10000000000" step="10000" value={acCost} onChange={(event) => setAcCost(event.target.value)} />
      </label>
      <label>DC cost per station (₹)
        <input type="number" min="0" max="10000000000" step="10000" value={dcCost} onChange={(event) => setDcCost(event.target.value)} />
      </label>
      <label>Extra allowance per site (₹)
        <input type="number" min="0" max="10000000000" step="10000" value={siteAllowance} onChange={(event) => setSiteAllowance(event.target.value)} />
        <small>Optional civil works, grid upgrades or land costs</small>
      </label>
    </div>
    {total === null ? <p className="project-gis-cost-error" role="alert">Enter valid non-negative INR costs to calculate the scenario.</p>
      : <div className="project-gis-cost-results" aria-live="polite">
        <div><span>Estimated total</span><strong>{inr(total)}</strong><small>{sites} sites · {acStations} AC · {dcStations} DC</small></div>
        {budgetInr > 0 && <div><span>Project budget</span><strong>{inr(budgetInr)}</strong><small>{total <= budgetInr ? `${inr(budgetInr - total)} remaining` : `${inr(total - budgetInr)} above budget`}</small></div>}
      </div>}
    <p className="project-gis-cost-footnote">This is a planning calculation. It does not verify land rights, electrical capacity, charger specification, permissions, taxes or a supplier price. Add any known site costs to the allowance.</p>
  </details>
}
