import { useState } from 'react'
import { DEFAULT_AC_STATION_COST_INR, DEFAULT_DC_STATION_COST_INR } from './NearbyCostEstimate'

const inr = (amount: number) => `₹${Math.round(amount).toLocaleString('en-IN')}`

export default function CandidateCostPopup({ budgetInr }: { budgetInr: number }) {
  const [stationType, setStationType] = useState<'AC' | 'DC'>('AC')
  const [acCost, setAcCost] = useState(String(DEFAULT_AC_STATION_COST_INR))
  const [dcCost, setDcCost] = useState(String(DEFAULT_DC_STATION_COST_INR))
  const [extraCost, setExtraCost] = useState('0')
  const stationCost = stationType === 'AC' ? acCost : dcCost
  const values = [stationCost, extraCost].map((value) => value.trim() === '' ? NaN : Number(value))
  const valid = values.every((value) => Number.isFinite(value) && value >= 0 && value <= 10_000_000_000)
  const total = valid ? values[0] + values[1] : null

  return <div className="project-candidate-popup-cost" onClick={(event) => event.stopPropagation()}>
    <strong>Estimate one station here</strong>
    <label>Station type<select value={stationType} onChange={(event) => setStationType(event.target.value as 'AC' | 'DC')}>
      <option value="AC">AC station</option><option value="DC">DC station</option>
    </select></label>
    <label>Estimated station cost (₹)<input type="number" min="0" max="10000000000" step="10000" value={stationCost}
      onChange={(event) => stationType === 'AC' ? setAcCost(event.target.value) : setDcCost(event.target.value)} /></label>
    <label>Extra site costs (₹)<input type="number" min="0" max="10000000000" step="10000" value={extraCost} onChange={(event) => setExtraCost(event.target.value)} /></label>
    {total === null ? <small role="alert">Enter valid non-negative costs.</small> : <p><span>Illustrative total</span><b>{inr(total)}</b>{budgetInr > 0 && <small>{(total / budgetInr * 100).toFixed(1)}% of project budget</small>}</p>}
    <small>Per station, not a quote. Land, power, permits and field feasibility need verification.</small>
  </div>
}
