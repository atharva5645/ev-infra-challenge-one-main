import { initializeApp, getApps } from '@firebase/app'
import {
  GoogleAuthProvider, getAuth, onAuthStateChanged, signInWithPopup,
  signInWithEmailAndPassword, signOut, type User,
} from '@firebase/auth'

const config = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
}
export const configured = Boolean(config.apiKey && config.authDomain && config.projectId && config.appId)
const app = configured && import.meta.env.VITE_AUTH_MODE !== 'demo'
  ? (getApps()[0] || initializeApp(config)) : null
const auth = app ? getAuth(app) : null

export function observe(listener: (user: User | null) => void): () => void {
  if (!auth) { listener(null); return () => undefined }
  return onAuthStateChanged(auth, listener)
}
export async function googleLogin(): Promise<void> {
  if (!auth) throw new Error('Firebase Authentication is not configured.')
  await signInWithPopup(auth, new GoogleAuthProvider())
}
export async function emailLogin(email: string, password: string): Promise<void> {
  if (!auth) throw new Error('Firebase Authentication is not configured.')
  await signInWithEmailAndPassword(auth, email, password)
}
export async function logout(): Promise<void> {
  if (auth) await signOut(auth)
}
export async function idToken(): Promise<string> {
  if (!auth?.currentUser) throw new Error('Sign in is required.')
  return auth.currentUser.getIdToken()
}
