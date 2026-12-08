import { Layers3, MapPin, Zap } from 'lucide-react'
import type { GisCandidate, GisCell, GisLayers } from '../services/gisApi'

const count = (value: number) => value.toLocaleString('en-IN')
const share = (part: number, total: number) => total > 0 ? `${(part / total) * 100}%` : '0%'

export default function ProjectGisOverview({ layers, cells, candidates }: {
  layers: GisLayers; cells: GisCell[]; candidates: GisCandidate[]
}) {
  const inside = layers.chargers.length
  const border = layers.nearby_chargers.length
  const chargerTotal = inside + border
  const high = cells.filter((cell) => cell.coverage_gap_score >= 70).length
  const moderate = cells.filter((cell) => cell.coverage_gap_score >= 50 && cell.coverage_gap_score < 70).length
  const lower = cells.length - high - moderate
  const planning = candidates.filter((candidate) => candidate.is_active !== false && candidate.recommendation_status !== 'rejected')
  const shortlisted = planning.filter((candidate) => candidate.recommendation_status === 'shortlisted').length

  return <div className="project-gis-overview" aria-label="Map summary">
    <article className="project-gis-overview-card">
      <div className="project-gis-overview-heading"><span className="project-gis-overview-icon chargers"><Zap size={18} aria-hidden="true" /></span><span>Known chargers</span></div>
      <div className="project-gis-overview-figures"><div><strong>{count(inside)}</strong><span>In area</span></div><div><strong>{count(border)}</strong><span>Across border</span></div></div>
      <div className="project-gis-overview-track" role="img" aria-label={`${inside} charger records in the area, ${border} within ${layers.border_context_km} kilometres across its border`}>
        <i className="inside" style={{ width: share(inside, chargerTotal) }} /><i className="border" style={{ width: share(border, chargerTotal) }} />
      </div>
      <small>Directory records · {layers.border_context_km} km border view</small>
    </article>
    <article className="project-gis-overview-card">
      <div className="project-gis-overview-heading"><span className="project-gis-overview-icon gaps"><Layers3 size={18} aria-hidden="true" /></span><span>Coverage gaps</span></div>
      <div className="project-gis-overview-primary"><strong>{count(high)}</strong><span>High priority cells</span></div>
      <div className="project-gis-overview-track" role="img" aria-label={`${high} high, ${moderate} moderate, and ${lower} lower gap cells`}>
        <i className="high" style={{ width: share(high, cells.length) }} /><i className="moderate" style={{ width: share(moderate, cells.length) }} /><i className="lower" style={{ width: share(lower, cells.length) }} />
      </div>
      <small>{cells.length ? `${count(cells.length)} cells screened` : 'Run analysis to see gaps'}</small>
    </article>
    <article className="project-gis-overview-card">
      <div className="project-gis-overview-heading"><span className="project-gis-overview-icon sites"><MapPin size={18} aria-hidden="true" /></span><span>Planning sites</span></div>
      <div className="project-gis-overview-primary"><strong>{count(planning.length)}</strong><span>Active candidates</span></div>
      <div className="project-gis-overview-track" role="img" aria-label={`${shortlisted} of ${planning.length} active candidates shortlisted`}>
        <i className="shortlisted" style={{ width: share(shortlisted, planning.length) }} /><i className="review" style={{ width: share(planning.length - shortlisted, planning.length) }} />
      </div>
      <small>{count(shortlisted)} shortlisted · field checks required</small>
    </article>
  </div>
}
