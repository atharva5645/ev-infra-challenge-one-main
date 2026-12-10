import * as demo from './auth/demoAuthService'
import * as firebase from './auth/firebaseAuthService'
import type { User as FirebaseUser } from '@firebase/auth'
import { API_BASE } from './apiBase'

const explicitAuthMode = (import.meta.env.VITE_AUTH_MODE || '').trim().toLowerCase()
const isProd = Boolean(import.meta.env.PROD) || import.meta.env.MODE === 'production'
export const authMode: 'demo' | 'firebase' = explicitAuthMode === 'demo'
  ? 'demo'
  : explicitAuthMode === 'firebase'
    ? 'firebase'
    : (!isProd && !firebase.configured)
      ? 'demo'
      : 'firebase'
export const authConfigured = authMode === 'demo' || firebase.configured
export type AuthUser = demo.DemoUser | FirebaseUser

export type Officer = {
  id: number; email: string; name: string; organization: string | null
  designation: string | null; role: 'admin' | 'planning_officer' | 'reviewer'
  approval_status: 'pending' | 'approved' | 'rejected' | 'suspended'; is_active: boolean
}

export function observeAuth(listener: (user: AuthUser | null) => void): () => void {
  return authMode === 'demo' ? demo.observe(listener) : firebase.observe(listener)
}
export async function googleLogin(): Promise<void> {
  if (authMode === 'demo') throw new Error('Google sign-in is unavailable in demo mode.')
  await firebase.googleLogin()
}
export async function emailLogin(email: string, password: string): Promise<void> {
  if (authMode === 'demo') { await demo.login(email, password); return }
  await firebase.emailLogin(email, password)
}
export async function logout(): Promise<void> {
  if (authMode === 'demo') await demo.logout()
  else await firebase.logout()
}

export async function privateRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const identityHeaders: Record<string, string> = authMode === 'demo'
    ? (() => { const user = demo.getCurrentUser(); if (!user) throw new Error('Sign in is required.'); return { 'X-Demo-User-ID': user.id } })()
    : { Authorization: `Bearer ${await firebase.idToken()}` }
  let response: Response
  try { response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...init.headers, ...identityHeaders },
  }) } catch { throw new Error('Could not reach the API. Check that the backend is running and retry.') }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const message = typeof body?.detail === 'string' ? body.detail : `Private API request failed (${response.status}) at ${path}.`
    throw Object.assign(new Error(message), { status: response.status })
  }
  if (!body || body.success !== true || !Object.prototype.hasOwnProperty.call(body, 'data')) {
    throw new Error(`Invalid API response at ${path}. Check the API base URL and backend version.`)
  }
  return body.data as T
}

export const loadOfficer = () => privateRequest<Officer>('/api/v1/me')
