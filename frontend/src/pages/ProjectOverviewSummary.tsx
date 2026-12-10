import { useEffect, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { getVahanSummary } from '../services/vahanApi'
import { getGisAnalysis } from '../services/gisApi'
import { getBudget, getScenarios } from '../services/budgetApi'
import { listReports, previewReport } from '../services/reportApi'

type Summary = { label: string; value: string; detail: string; tab: 'vahan' | 'gis' | 'budget' | 'report' }
export default function ProjectOverviewSummary({ projectId, projectStatus, onGo }: {
  projectId: number; projectStatus: string; onGo: (tab: 'vahan' | 'gis' | 'budget' | 'report') => void
}) {
  const [items, setItems] = useState<Summary[] | null>(null)
  useEffect(() => {
    let live = true
    void Promise.allSettled([getVahanSummary(projectId), getGisAnalysis(projectId), getBudget(projectId),
      getScenarios(projectId), listReports(projectId), previewReport(projectId)]).then((results) => {
      if (!live) return
      const value = <T,>(index: number): T | null => results[index].status === 'fulfilled' ? results[index].value as T : null
      const vahan = value<Awaited<ReturnType<typeof getVahanSummary>>>(0)
      const gis = value<Awaited<ReturnType<typeof getGisAnalysis>>>(1)
      const budget = value<Awaited<ReturnType<typeof getBudget>>>(2)
      const scenarios = value<Awaited<ReturnType<typeof getScenarios>>>(3)
      const reports = value<Awaited<ReturnType<typeof listReports>>>(4)
      const preview = value<Awaited<ReturnType<typeof previewReport>>>(5)
      setItems([
        { label: 'Project status', value: projectStatus.replace(/_/g, ' '), detail: 'Planning inputs', tab: 'budget' },
        { label: 'VAHAN dataset', value: vahan?.dataset ? `Version ${vahan.dataset.version_number}` : 'Missing', detail: vahan?.dataset?.source_type === 'synthetic' ? 'Synthetic demo data' : vahan?.dataset?.verification_status?.replace(/_/g, ' ') || 'Select a dataset', tab: 'vahan' },
        { label: 'GIS analysis', value: gis ? `Version ${gis.version_number}` : 'Missing', detail: gis ? `${gis.summary.high_priority_cells} high-priority gap zones` : 'Run analysis', tab: 'gis' },
        { label: 'Shortlisted sites', value: String(budget?.shortlisted_site_count ?? 0), detail: 'Candidate sites for planning', tab: 'gis' },
        { label: 'Budget scenario', value: scenarios?.length ? scenarios[0].name : 'Missing', detail: scenarios?.length ? `${scenarios[0].result.funded_site_count} sites in scenario` : 'Save a scenario', tab: 'budget' },
        { label: 'Planning impact', value: preview?.ready ? `${preview.report?.impact.high_gap_near_funded ?? 0} gap cells near sites` : 'Pending', detail: preview?.ready ? 'Planning proximity estimate' : 'Complete the report inputs', tab: 'report' },
        { label: 'Latest report', value: reports?.length ? reports[0].report_id : 'Not generated', detail: reports?.length ? `${reports[0].status} · ${new Date(reports[0].generated_at).toLocaleDateString('en-IN')}` : 'Generate a planning report', tab: 'report' },
      ])
    })
    return () => { live = false }
  }, [projectId, projectStatus])
  return <div className="project-home-summary"><h3>Planning progress</h3><div>{items ? items.map((item) => <button key={item.label} type="button" onClick={() => onGo(item.tab)}><span>{item.label}</span><strong>{item.value}</strong><small>{item.detail}</small><ArrowRight size={15} aria-hidden="true" /></button>) : <p>Loading planning progress…</p>}</div></div>
}
