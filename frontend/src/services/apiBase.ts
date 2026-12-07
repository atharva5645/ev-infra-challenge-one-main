// Empty means same-origin. Vite proxies /api locally; the backend serves it
// directly when the built frontend is mounted by FastAPI.
const configured = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')

export const API_BASE = !configured || configured.startsWith('/') || /^https?:\/\//i.test(configured)
  ? configured
  : /^localhost(:|$)|^127\.0\.0\.1(:|$)/i.test(configured)
    ? `http://${configured}`
    : `https://${configured}`
