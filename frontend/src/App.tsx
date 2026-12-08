import { lazy, Suspense, useEffect, useState } from 'react'
import {
  BookOpen, ChartNoAxesColumnIncreasing, CircleDot, FileText, Focus,
  Map, Menu, PanelLeftClose, PanelLeftOpen, Route as RouteIcon, X, Zap,
} from 'lucide-react'
import NationalMap from './components/NationalMap'
import { Link, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { AuthGate } from './components/AuthGate'
import Login from './pages/Login'
import Workspace from './pages/Workspace'
import ProjectDetail from './pages/ProjectDetail'
import Admin from './pages/Admin'
import { pingHealth } from './services/chargerApi'
const DecisionDashboard = lazy(() => import('./components/DecisionDashboard'))
const GapAssessment = lazy(() => import('./components/GapAssessment'))
const ChargerPlanner = lazy(() => import('./components/ChargerPlanner'))
const BudgetOptimizer = lazy(() => import('./components/BudgetOptimizer'))
const TripPlanner = lazy(() => import('./components/TripPlanner'))
const MethodologyData = lazy(() => import('./components/MethodologyData'))
const ReportsScalability = lazy(() => import('./components/ReportsScalability'))

const sections = [
  { name: 'National Map', icon: Map, subtitle: 'EV infrastructure intelligence platform' },
  { name: 'Dashboard', icon: ChartNoAxesColumnIncreasing, subtitle: 'A nationwide overview of charging infrastructure' },
  { name: 'Gap Assessment', icon: Focus, subtitle: 'Identify underserved areas and infrastructure gaps' },
  { name: 'Charger Planner', icon: Zap, subtitle: 'Explore charging site planning across India' },
  { name: 'Budget Optimizer', icon: CircleDot, subtitle: 'Plan investment for future charging networks' },
  { name: 'Trip Planner', icon: RouteIcon, subtitle: 'Plan journeys around EV charging availability' },
  { name: 'Methodology & Data', icon: BookOpen, subtitle: 'Learn about the data behind this platform' },
  { name: 'Reports & Scalability', icon: FileText, subtitle: 'Review reports and network scalability' },
]

function PublicPlatform() {
  const location = useLocation()
  const navigate = useNavigate()
  const inWorkspace = location.pathname.startsWith('/workspace')
  const projectDetail = location.pathname.startsWith('/workspace/projects/')
  const active = sections.find((section) => section.name === new URLSearchParams(location.search).get('section'))?.name || 'National Map'
  const [menuOpen, setMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const current = inWorkspace
    ? { name: 'Officer Workspace', subtitle: projectDetail ? '' : 'Private government planning workspace' }
    : sections.find((section) => section.name === active)!

  useEffect(() => {
    const timer = window.setTimeout(() => {
      window.dispatchEvent(new Event('resize'))
    }, 220)
    return () => window.clearTimeout(timer)
  }, [sidebarCollapsed])

  useEffect(() => {
    const handler = () => navigate('/?section=Budget%20Optimizer')
    window.addEventListener('switch-to-budget-optimizer', handler)
    return () => window.removeEventListener('switch-to-budget-optimizer', handler)
  }, [navigate])

  // Keep the Render free-tier backend awake while this page is open.
  useEffect(() => {
    const ping = () => { void pingHealth() }
    ping()
    const interval = window.setInterval(ping, 10 * 60 * 1000)
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') ping()
    }
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [])

  return (
    <main className="viewport">
      <div className={`app-shell ${sidebarCollapsed ? 'sidebar-collapsed' : ''}`}>
        <button className="mobile-menu" aria-label={menuOpen ? 'Close navigation' : 'Open navigation'} onClick={() => setMenuOpen(!menuOpen)}>
          {menuOpen ? <X size={20} /> : <Menu size={20} />}
        </button>
        {menuOpen && <button className="scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
        <aside className={`sidebar ${menuOpen ? 'sidebar-open' : ''}`}>
          <div className="brand">
            {!sidebarCollapsed && (
              <>
                <div className="brand-mark"><Zap size={23} strokeWidth={1.9} /></div>
                <div className="brand-copy"><strong>EV INFRA</strong><span>MAP INDIA</span></div>
              </>
            )}
            <button
              type="button"
              className="sidebar-toggle"
              aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              onClick={() => setSidebarCollapsed((prev) => !prev)}
            >
              {sidebarCollapsed ? <PanelLeftOpen size={18} strokeWidth={1.8} /> : <PanelLeftClose size={18} strokeWidth={1.8} />}
            </button>
          </div>
          <div className="sidebar-rule" />
          <nav aria-label="Main navigation">
            {sections.map(({ name, icon: ItemIcon }) => (
              <button
                key={name}
                className={`nav-item ${!inWorkspace && active === name ? 'active' : ''}`}
                aria-current={!inWorkspace && active === name ? 'page' : undefined}
                title={sidebarCollapsed ? name : undefined}
                onClick={() => { setMenuOpen(false); navigate(name === 'National Map' ? '/' : `/?section=${encodeURIComponent(name)}`) }}
              >
                <ItemIcon size={17} strokeWidth={1.8} /><span>{name}</span>
              </button>
            ))}
            <Link className={`nav-item ${inWorkspace ? 'active' : ''}`} aria-current={inWorkspace ? 'page' : undefined} to="/workspace" onClick={() => setMenuOpen(false)}><Zap size={17} /><span>Officer Workspace</span></Link>
          </nav>
        </aside>

        <section className="workspace" tabIndex={0} role="region" aria-label="Main page content">
          <header className={`page-header${projectDetail ? ' project-shell-header' : ''}`}>
            <div><h1>{current.name}</h1>{current.subtitle && <p>{current.subtitle}</p>}</div>
            <span className="demo-badge"><i />{inWorkspace ? 'OFFICER' : active === 'National Map' ? 'BEE DATA' : active === 'Dashboard' || active === 'Gap Assessment' ? 'ANALYTICS' : 'DEMO'}</span>
          </header>
          <Suspense fallback={<div className="page-load-state" role="status"><span className="planning-spinner" /> Loading {current.name}…</div>}>
            {inWorkspace ? <AuthGate>{projectDetail ? <ProjectDetail embedded /> : <Workspace embedded />}</AuthGate> : active === 'National Map' ? <NationalMap /> : active === 'Dashboard' ? <DecisionDashboard /> : active === 'Gap Assessment' ? <GapAssessment /> : active === 'Charger Planner' ? <ChargerPlanner /> : active === 'Budget Optimizer' ? <BudgetOptimizer /> : active === 'Trip Planner' ? <TripPlanner /> : active === 'Methodology & Data' ? <MethodologyData /> : <ReportsScalability />}
          </Suspense>
        </section>
      </div>
    </main>
  )
}

export default function App() {
  return <Routes>
    <Route path="/" element={<PublicPlatform />} />
    <Route path="/login" element={<Login />} />
    <Route path="/workspace" element={<PublicPlatform />} />
    <Route path="/workspace/projects/:projectId" element={<PublicPlatform />} />
    <Route path="/admin" element={<AuthGate admin><Admin /></AuthGate>} />
    <Route path="*" element={<PublicPlatform />} />
  </Routes>
}
