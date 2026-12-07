export type DemoUser = {
  id: 'demo-officer-01'
  name: 'Government Planning Officer'
  email: 'planner@demo.gov.in'
  role: 'planning_officer'
}

const STORAGE_KEY = 'ev-infra:demo-session'
const DEMO_USER: DemoUser = {
  id: 'demo-officer-01',
  name: 'Government Planning Officer',
  email: 'planner@demo.gov.in',
  role: 'planning_officer',
}
const listeners = new Set<(user: DemoUser | null) => void>()

export function getCurrentUser(): DemoUser | null {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (!stored) return null
    const parsed: unknown = JSON.parse(stored)
    if (!parsed || typeof parsed !== 'object') return null
    const user = parsed as Record<string, unknown>
    if (user.id !== DEMO_USER.id || user.name !== DEMO_USER.name ||
        user.email !== DEMO_USER.email || user.role !== DEMO_USER.role ||
        Object.keys(user).sort().join(',') !== 'email,id,name,role') return null
    return DEMO_USER
  } catch {
    return null
  }
}

export function isAuthenticated(): boolean { return getCurrentUser() !== null }

export async function login(email: string, password: string): Promise<DemoUser> {
  if (email.trim().toLowerCase() !== DEMO_USER.email || password !== 'demo123') {
    throw new Error('Incorrect demo email or password.')
  }
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(DEMO_USER))
  listeners.forEach((listener) => listener(DEMO_USER))
  return DEMO_USER
}

export async function logout(): Promise<void> {
  window.localStorage.removeItem(STORAGE_KEY)
  listeners.forEach((listener) => listener(null))
}

export function observe(listener: (user: DemoUser | null) => void): () => void {
  listeners.add(listener)
  listener(getCurrentUser())
  return () => { listeners.delete(listener) }
}
