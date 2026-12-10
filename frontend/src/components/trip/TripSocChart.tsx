import type { TripDeadZone, TripSocPoint } from '../../types/trip'

type TripSocChartProps = {
  profile: TripSocPoint[]
  distanceKm: number
  reservePct: number
  deadZones: TripDeadZone[]
}

export default function TripSocChart({
  profile,
  distanceKm,
  reservePct,
  deadZones,
}: TripSocChartProps) {
  if (profile.length < 2 || distanceKm <= 0) {
    return <p className="trip-muted">SoC progression chart unavailable for an infeasible route.</p>
  }

  const width = 620
  const height = 190
  const padL = 42
  const padR = 16
  const padT = 16
  const padB = 30
  const plotW = width - padL - padR
  const plotH = height - padT - padB

  const xFor = (km: number) => padL + (Math.min(distanceKm, Math.max(0, km)) / distanceKm) * plotW
  const yFor = (soc: number) => padT + ((100 - Math.min(100, Math.max(0, soc))) / 100) * plotH

  const pathD = profile
    .map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${xFor(pt.distance_km).toFixed(1)} ${yFor(pt.soc_pct).toFixed(1)}`)
    .join(' ')

  const reserveY = yFor(reservePct)
  const ticks = [0, 25, 50, 75, 100]

  return (
    <div className="trip-soc-chart-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} className="trip-soc-chart" role="img" aria-label="Battery state of charge versus route distance">
        {deadZones.map((dz) => {
          const x1 = xFor(dz.start_km)
          const x2 = xFor(dz.end_km)
          return (
            <rect
              key={dz.id}
              x={x1}
              y={padT}
              width={Math.max(3, x2 - x1)}
              height={plotH}
              fill={dz.severity === 'dead_zone' ? 'rgba(220, 38, 38, 0.14)' : 'rgba(217, 119, 6, 0.12)'}
            />
          )
        })}

        {ticks.map((pct) => (
          <g key={pct}>
            <line x1={padL} y1={yFor(pct)} x2={width - padR} y2={yFor(pct)} stroke="#e7eee8" strokeWidth="1" />
            <text x={padL - 6} y={yFor(pct) + 3} textAnchor="end" fontSize="10" fill="#5e7065">
              {pct}%
            </text>
          </g>
        ))}

        <line
          x1={padL}
          y1={reserveY}
          x2={width - padR}
          y2={reserveY}
          stroke="#c05621"
          strokeWidth="1.5"
          strokeDasharray="5 4"
        />
        <text x={width - padR - 2} y={reserveY - 4} textAnchor="end" fontSize="9.5" fill="#9c4221" fontWeight="600">
          Min reserve {reservePct.toFixed(0)}%
        </text>

        <path d={pathD} fill="none" stroke="#078f85" strokeWidth="2.6" strokeLinejoin="round" />

        {profile.map((pt, idx) => (
          <circle
            key={`${idx}-${pt.distance_km}-${pt.soc_pct}`}
            cx={xFor(pt.distance_km)}
            cy={yFor(pt.soc_pct)}
            r={idx === 0 || idx === profile.length - 1 ? 4 : 3.2}
            fill="#14563e"
            stroke="#fff"
            strokeWidth="1.5"
          >
            <title>{`${pt.distance_km.toFixed(1)} km: ${pt.soc_pct.toFixed(0)}% SoC`}</title>
          </circle>
        ))}

        <text x={padL} y={height - 8} fontSize="10" fill="#5e7065">0 km</text>
        <text x={padL + plotW / 2} y={height - 8} textAnchor="middle" fontSize="10" fill="#5e7065">
          {Math.round(distanceKm / 2)} km
        </text>
        <text x={width - padR} y={height - 8} textAnchor="end" fontSize="10" fill="#5e7065">
          {distanceKm.toFixed(0)} km
        </text>
      </svg>
    </div>
  )
}
