import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Officer } from '../services/auth'
import { addMember, approveOfficer, listOfficers, removeMember } from '../services/projectsApi'

export default function Admin() {
  const [officers, setOfficers] = useState<Officer[]>([])
  const [projectId, setProjectId] = useState('')
  const [officerId, setOfficerId] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const refresh = () => void listOfficers().then(setOfficers).catch((reason: Error) => setError(reason.message))
  useEffect(refresh, [])
  async function approval(id: number, status: string) {
    setError(''); setMessage('')
    try { await approveOfficer(id, status); refresh(); setMessage('Officer status updated.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Update failed.') }
  }
  async function membership(remove: boolean) {
    setError(''); setMessage('')
    try {
      if (remove) await removeMember(Number(projectId), Number(officerId))
      else await addMember(Number(projectId), Number(officerId), 'viewer')
      setMessage(remove ? 'Assignment removed.' : 'Officer assigned as viewer.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Assignment failed.') }
  }
  return <main className="private-page"><header className="private-header"><div><span className="private-eyebrow">EV INFRA MAP INDIA</span><h1>Officer Administration</h1></div><nav><Link to="/workspace">Workspace</Link></nav></header>
    {error && <p role="alert" className="private-error">{error}</p>}{message && <p role="status">{message}</p>}
    <section className="private-section"><h2>Officer approvals</h2><div className="private-list">{officers.map((officer) => <div className="private-list-row" key={officer.id}><div><strong>{officer.name}</strong><span>{officer.email} · ID {officer.id} · {officer.role} · {officer.approval_status}</span></div>{officer.role !== 'admin' && <div><button onClick={() => void approval(officer.id, 'approved')}>Approve / Reactivate</button><button onClick={() => void approval(officer.id, 'rejected')}>Reject</button><button onClick={() => void approval(officer.id, 'suspended')}>Suspend</button></div>}</div>)}</div></section>
    <section className="private-section"><h2>Project assignments</h2><p>Use project and approved officer IDs. Assignments grant project viewing only.</p><div className="private-actions"><label>Project ID<input type="number" min="1" value={projectId} onChange={(e) => setProjectId(e.target.value)} /></label><label>Officer ID<input type="number" min="1" value={officerId} onChange={(e) => setOfficerId(e.target.value)} /></label><button disabled={!projectId || !officerId} onClick={() => void membership(false)}>Assign</button><button disabled={!projectId || !officerId} onClick={() => void membership(true)}>Remove</button></div></section>
  </main>
}
