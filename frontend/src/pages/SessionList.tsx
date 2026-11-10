import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { SessionSummary } from '../types'

const STATE_LABELS: Record<string, string> = {
  interviewing: 'Interviewing',
  checkpoint_ready: 'Checkpoint Ready',
  awaiting_confirmation: 'Awaiting Confirmation',
  generating: 'Generating…',
  draft_ready: 'Draft Ready',
  revision: 'Revision',
  finalised: 'Finalised',
}

const STATE_COLOURS: Record<string, string> = {
  interviewing: '#0062cc',
  checkpoint_ready: '#6610f2',
  awaiting_confirmation: '#fd7e14',
  generating: '#20c997',
  draft_ready: '#198754',
  revision: '#dc3545',
  finalised: '#1a2744',
}

export default function SessionList() {
  const navigate = useNavigate()
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.listSessions()
      .then((data) => setSessions(data.sessions))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [])

  const handleCreate = async () => {
    if (creating) return
    setCreating(true)
    setError(null)
    try {
      const data = await api.createSession(newTitle.trim() || 'New Case Study')
      navigate(`/session/${data.session.id}`)
    } catch (err: unknown) {
      setError((err as Error).message)
      setCreating(false)
    }
  }

  const handleDelete = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    if (!confirm('Delete this case study? This cannot be undone.')) return
    try {
      await api.deleteSession(id)
      setSessions((prev) => prev.filter((s) => s.id !== id))
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  return (
    <div style={styles.page}>
      {/* Header */}
      <header style={styles.header}>
        <div style={styles.headerInner}>
          <div>
            <div style={styles.brandName}>Jaarvis Technologies</div>
            <div style={styles.appTitle}>Case Study Agent</div>
          </div>
          <div style={styles.tagline}>Honest advice. Built to last.</div>
        </div>
      </header>

      <main style={styles.main}>
        {/* Create new */}
        <section style={styles.createSection} aria-label="Create new case study">
          <h2 style={styles.sectionTitle}>Start a new case study</h2>
          <div style={styles.createForm}>
            <input
              type="text"
              placeholder="Working title (e.g. 'Bapcor SAP Delivery')"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleCreate()}
              style={{ flex: 1, ...styles.input }}
              aria-label="Case study title"
            />
            <button
              onClick={handleCreate}
              disabled={creating}
              style={styles.primaryBtn}
              aria-label="Create new case study"
            >
              {creating ? 'Creating…' : '+ New Case Study'}
            </button>
          </div>
        </section>

        {error && (
          <div role="alert" style={styles.error}>
            {error}
          </div>
        )}

        {/* Session list */}
        <section aria-label="Saved case studies">
          <h2 style={styles.sectionTitle}>
            {sessions.length > 0 ? `Saved case studies (${sessions.length})` : 'No case studies yet'}
          </h2>

          {loading ? (
            <div style={styles.loading} aria-live="polite">Loading…</div>
          ) : sessions.length === 0 ? (
            <p style={{ color: 'var(--color-text-muted)' }}>
              Create your first case study above to get started.
            </p>
          ) : (
            <ul style={styles.list} role="list">
              {sessions.map((session) => (
                <li key={session.id} style={styles.listItem}>
                  <button
                    style={styles.sessionCard}
                    onClick={() => navigate(`/session/${session.id}`)}
                    aria-label={`Open case study: ${session.title}`}
                  >
                    <div style={styles.sessionTop}>
                      <span style={styles.sessionTitle}>{session.title}</span>
                      <span
                        style={{
                          ...styles.stateBadge,
                          background: STATE_COLOURS[session.workflow_state] ?? '#6c757d',
                        }}
                      >
                        {STATE_LABELS[session.workflow_state] ?? session.workflow_state}
                      </span>
                    </div>
                    <div style={styles.sessionMeta}>
                      {session.updated_at
                        ? `Last updated ${new Date(session.updated_at).toLocaleDateString('en-AU', {
                            day: 'numeric',
                            month: 'short',
                            year: 'numeric',
                          })}`
                        : 'Recently created'}
                    </div>
                  </button>
                  <button
                    style={styles.deleteBtn}
                    onClick={(e) => handleDelete(session.id, e)}
                    aria-label={`Delete case study: ${session.title}`}
                    title="Delete"
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </main>
    </div>
  )
}

const styles: Record<string, React.CSSProperties> = {
  page: { minHeight: '100vh', display: 'flex', flexDirection: 'column' },
  header: {
    background: 'var(--color-brand)',
    color: '#fff',
    padding: '1rem 1.5rem',
    boxShadow: 'var(--shadow)',
  },
  headerInner: {
    maxWidth: 900,
    margin: '0 auto',
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  brandName: { fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.08em', opacity: 0.7 },
  appTitle: { fontSize: '1.25rem', fontWeight: 600 },
  tagline: { fontSize: '0.8rem', opacity: 0.65, fontStyle: 'italic' },
  main: {
    flex: 1,
    maxWidth: 900,
    margin: '0 auto',
    width: '100%',
    padding: '2rem 1.5rem',
    display: 'flex',
    flexDirection: 'column',
    gap: '2rem',
  },
  createSection: {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius)',
    padding: '1.5rem',
    boxShadow: 'var(--shadow)',
  },
  sectionTitle: { fontSize: '1rem', fontWeight: 600, marginBottom: '1rem', color: 'var(--color-brand)' },
  createForm: { display: 'flex', gap: '0.75rem', flexWrap: 'wrap' },
  input: { padding: '0.6rem 0.75rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', minWidth: 220 },
  primaryBtn: {
    background: 'var(--color-accent)',
    color: '#fff',
    padding: '0.6rem 1.25rem',
    borderRadius: 'var(--radius)',
    whiteSpace: 'nowrap',
  },
  error: {
    background: '#fff3cd',
    border: '1px solid #ffc107',
    borderRadius: 'var(--radius)',
    padding: '0.75rem 1rem',
    color: '#856404',
    fontSize: '0.875rem',
  },
  loading: { color: 'var(--color-text-muted)', padding: '1rem 0' },
  list: { listStyle: 'none', display: 'flex', flexDirection: 'column', gap: '0.75rem' },
  listItem: { position: 'relative' },
  sessionCard: {
    display: 'block',
    width: '100%',
    textAlign: 'left',
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius)',
    padding: '1rem 1.25rem',
    boxShadow: 'var(--shadow)',
    cursor: 'pointer',
    transition: 'box-shadow 0.15s, border-color 0.15s',
  },
  sessionTop: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' },
  sessionTitle: { fontWeight: 600, fontSize: '0.95rem' },
  stateBadge: {
    fontSize: '0.7rem',
    fontWeight: 600,
    color: '#fff',
    padding: '0.2em 0.6em',
    borderRadius: 20,
    whiteSpace: 'nowrap',
  },
  sessionMeta: { fontSize: '0.775rem', color: 'var(--color-text-muted)', marginTop: '0.3rem' },
  deleteBtn: {
    position: 'absolute',
    top: '0.5rem',
    right: '0.5rem',
    background: 'transparent',
    color: 'var(--color-text-muted)',
    fontSize: '1.1rem',
    lineHeight: 1,
    padding: '0.2rem 0.4rem',
    borderRadius: 4,
    border: 'none',
  },
}
