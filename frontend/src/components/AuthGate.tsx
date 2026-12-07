import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { loadOfficer, logout, observeAuth, type AuthUser, type Officer } from '../services/auth'

type Session = { user: AuthUser | null; officer: Officer | null; loading: boolean; profileError: string | null; refresh: () => Promise<void> }
const SessionContext = createContext<Session | null>(null)
export function useSession(): Session {
  const value = useContext(SessionContext)
  if (!value) throw new Error('Session provider missing')
  return value
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [officer, setOfficer] = useState<Officer | null>(null)
  const [loading, setLoading] = useState(true)
  const [profileError, setProfileError] = useState<string | null>(null)
  async function refresh() {
    if (!user) return
    setLoading(true)
    setProfileError(null)
    try { setOfficer(await loadOfficer()) }
    catch (reason) {
      setOfficer(null)
      setProfileError(reason instanceof Error ? reason.message : 'Could not load your officer profile.')
    } finally { setLoading(false) }
  }
  useEffect(() => observeAuth(async (next) => {
    setLoading(true)
    setUser(next)
    setOfficer(null)
    setProfileError(null)
    if (next) {
      try { setOfficer(await loadOfficer()) }
      catch (reason) { setProfileError(reason instanceof Error ? reason.message : 'Could not load your officer profile.') }
    }
    setLoading(false)
  }), [])
  return <SessionContext.Provider value={{ user, officer, loading, profileError, refresh }}>{children}</SessionContext.Provider>
}

export function AuthGate({ children, admin = false }: { children: ReactNode; admin?: boolean }) {
  const { user, officer, loading, profileError, refresh } = useSession()
  const location = useLocation()
  if (loading) return <div className="private-center">Checking account access…</div>
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  if (!officer) return <main className="private-center"><div className="private-card">
    <h1>Officer profile unavailable</h1>
    <p role="alert">{profileError || 'Could not load your officer profile.'}</p>
    <div className="private-actions"><button type="button" onClick={() => void refresh()}>Try again</button><button type="button" onClick={() => void logout()}>Sign out</button><Link to="/">Return to public map</Link></div>
  </div></main>
  if (officer.approval_status !== 'approved' || !officer.is_active) return <PendingApproval />
  if (admin && officer.role !== 'admin') return <div className="private-center">Administrator access is required. <Link to="/workspace">Workspace</Link></div>
  return <>{children}</>
}

function PendingApproval() {
  const { officer } = useSession()
  return <main className="private-center"><div className="private-card">
    <h1>{officer?.approval_status === 'pending' ? 'Account verification pending' : 'Workspace access unavailable'}</h1>
    <p>Your identity has been authenticated, but access to the Government Planning Workspace requires administrator approval.</p>
    <p>Current status: <strong>{officer?.approval_status}</strong></p>
    <div className="private-actions"><Link to="/">Return to Public Map</Link><button onClick={() => void logout()}>Sign Out</button></div>
  </div></main>
}
