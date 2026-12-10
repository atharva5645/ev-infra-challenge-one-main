import { useState, type FormEvent } from 'react'
import { ArrowLeft, ArrowRight, Eye, EyeOff, ShieldCheck } from 'lucide-react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { authConfigured, authMode, emailLogin, googleLogin } from '../services/auth'
import { useSession } from '../components/AuthGate'
import BrandMark from '../components/BrandMark'

function LoginIllustration() {
  return <aside className="login-visual" aria-label="EV charging network illustration">
    <div className="login-sun" /><div className="login-hill login-hill-back" /><div className="login-hill login-hill-front" />
    <svg className="login-route" viewBox="0 0 500 500" preserveAspectRatio="none" aria-hidden="true"><path d="M40 400 C120 335 151 390 220 286 S364 300 449 145" fill="none" stroke="#e9ffd0" strokeWidth="4" strokeLinecap="round" strokeDasharray="3 12" /><g fill="#d7ff75" stroke="#06422f" strokeWidth="4"><circle cx="40" cy="400" r="11" /><circle cx="220" cy="286" r="11" /><circle cx="449" cy="145" r="11" /></g></svg>
    <div className="login-map-pin"><BrandMark /></div>
    <div className="login-visual-copy"><span className="login-visual-rule" /><h2>Plan a stronger<br />charging network.</h2><p>Explore coverage, identify gaps and evaluate potential sites across India.</p></div>
  </aside>
}

export default function Login() {
  const { user, officer } = useSession()
  const [params] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const requested = params.get('next') || '/workspace'
  const next = (requested.startsWith('/workspace') && !requested.startsWith('//')) || requested === '/?section=Settings' ? requested : '/workspace'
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
  async function demoSignIn() {
    setBusy(true); setError('')
    try { await emailLogin('planner@demo.gov.in', 'demo123') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Demo sign-in failed.') }
    finally { setBusy(false) }
  }
  return <main className="private-center login-page"><section className="private-card login-card">
    <div className="login-form-panel">
      <div className="login-brand"><BrandMark className="brand-mark" /><span><strong>EV Infra</strong><small>MAP INDIA</small></span></div>
      <div className="login-form-body">
        <span className="login-eyebrow"><ShieldCheck size={15} /> OFFICER ACCESS</span>
        <h1>Welcome back</h1>
        <p className="login-subtitle">Sign in to your planning workspace.</p>
        {authMode === 'firebase' && !authConfigured && <p role="alert" className="private-error">Authentication is not configured for this deployment.</p>}
        {error && <p role="alert" className="private-error">{error}</p>}
        <form onSubmit={(event) => void submit(event)}>
          <label htmlFor="login-email">Email address</label>
          <input id="login-email" type="email" required autoComplete="email" placeholder="name@organization.gov.in" value={email} onChange={(event) => setEmail(event.target.value)} />
          <label htmlFor="login-password">Password</label>
          <div className="login-password-field"><input id="login-password" type={showPassword ? 'text' : 'password'} required autoComplete="current-password" placeholder="Enter your password" value={password} onChange={(event) => setPassword(event.target.value)} /><button type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? 'Hide password' : 'Show password'}>{showPassword ? <EyeOff size={18} /> : <Eye size={18} />}</button></div>
          <button className="private-primary login-submit" disabled={busy || !authConfigured}>{busy ? 'Signing in…' : <>Sign in <ArrowRight size={17} /></>}</button>
        </form>
        {authMode === 'firebase' && <div className="login-alternative"><span>or continue with</span><button type="button" disabled={busy || !authConfigured} onClick={() => void google()}><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M21.35 12.22c0-.68-.06-1.36-.18-2.02H12v3.82h5.24a4.48 4.48 0 0 1-1.94 2.94v2.47h3.15c1.84-1.7 2.9-4.2 2.9-7.21Z"/><path fill="#34A853" d="M12 21.5c2.63 0 4.84-.87 6.45-2.37l-3.15-2.47c-.87.59-1.99.94-3.3.94-2.54 0-4.7-1.72-5.47-4.03H3.28v2.54A9.75 9.75 0 0 0 12 21.5Z"/><path fill="#FBBC05" d="M6.53 13.57a5.86 5.86 0 0 1 0-3.14V7.89H3.28a9.75 9.75 0 0 0 0 8.22l3.25-2.54Z"/><path fill="#EA4335" d="M12 6.4c1.39 0 2.64.48 3.62 1.43l2.72-2.72A9.23 9.23 0 0 0 12 2.5a9.75 9.75 0 0 0-8.72 5.39l3.25 2.54C7.3 8.12 9.46 6.4 12 6.4Z"/></svg> Google</button></div>}
        {authMode === 'demo' && <div className="login-demo-note"><strong>Temporary demo access</strong><span>planner@demo.gov.in</span><span>Password: demo123</span><button type="button" onClick={() => void demoSignIn()} disabled={busy}>Continue as demo officer <ArrowRight size={15} /></button></div>}
      </div>
      <Link className="login-back" to="/"><ArrowLeft size={16} /> Return to public platform</Link>
    </div>
    <LoginIllustration />
  </section></main>
}
