import { useState, type FormEvent } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { authConfigured, authMode, emailLogin, googleLogin } from '../services/auth'
import { useSession } from '../components/AuthGate'

export default function Login() {
  const { user, officer } = useSession()
  const [params] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const requested = params.get('next') || '/workspace'
  const next = requested.startsWith('/workspace') && !requested.startsWith('//') ? requested : '/workspace'
  if (user && officer) return <Navigate to={next} replace />
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true); setError('')
    try { await emailLogin(email, password) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Sign-in failed.') }
    finally { setBusy(false) }
  }
  async function google() {
    setBusy(true); setError('')
    try { await googleLogin() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Google sign-in failed.') }
    finally { setBusy(false) }
  }
  return <main className="private-center"><section className="private-card login-card">
    <span className="private-eyebrow">EV INFRA MAP INDIA</span>
    <h1>Government Planning Workspace</h1>
    <p>{authMode === 'demo' ? 'Demo access for an infrastructure planning prototype.' : 'Secure access for authorized infrastructure planning personnel.'}</p>
    {authMode === 'firebase' && !authConfigured && <p role="alert">Firebase Authentication is not configured for this deployment.</p>}
    {error && <p role="alert" className="private-error">{error}</p>}
    {authMode === 'firebase' && <><button className="private-primary" disabled={busy || !authConfigured} onClick={() => void google()}>Continue with Google</button><div className="private-divider">or</div></>}
    <form onSubmit={(event) => void submit(event)}>
      <label>Email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label>Password<input type="password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
      <button className="private-primary" disabled={busy || !authConfigured}>Sign in</button>
    </form>
    {authMode === 'demo' && <p className="private-demo-credentials"><strong>Demo credentials</strong><br />planner@demo.gov.in<br />demo123</p>}
    <Link to="/">← Return to public platform</Link>
  </section></main>
}
