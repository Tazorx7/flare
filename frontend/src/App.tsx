import { FormEvent, Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import {
  Decision,
  IncidentDetail,
  IncidentSummary,
  RelatedIncident,
  getIncident,
  getRelated,
  listIncidents,
  login,
  logout,
  storedEmail,
  storedToken,
  submitReview,
} from './api'

const VoiceAssist = lazy(() => import('./VoiceAssist'))

const STATUS_FILTERS: { value: string; label: string; shortLabel: string }[] = [
  { value: '', label: 'All', shortLabel: 'All' },
  { value: 'PENDING_REVIEW', label: 'Pending review', shortLabel: 'Pending' },
  { value: 'NEEDS_INFORMATION', label: 'Needs info', shortLabel: 'Needs info' },
  { value: 'VERIFIED', label: 'Verified', shortLabel: 'Verified' },
  { value: 'REJECTED', label: 'Rejected', shortLabel: 'Rejected' },
]

const PULL_THRESHOLD = 56
const PULL_MAX = 88
const PULL_REFRESH_HEIGHT = 48

const STATUS_LABELS: Record<string, string> = {
  PENDING_REVIEW: 'Pending review',
  UNDER_REVIEW: 'Under review',
  VERIFIED: 'Verified',
  REJECTED: 'Rejected',
  NEEDS_INFORMATION: 'Needs information',
}

const DECISION_OPTIONS: { value: Decision; label: string; hint: string }[] = [
  { value: 'verified', label: 'Verify', hint: 'Recorded as reviewed and credible' },
  { value: 'needs_information', label: 'Needs info', hint: 'Follow up before deciding' },
  { value: 'rejected', label: 'Reject', hint: 'Not a valid or actionable report' },
]

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatTime(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

function Spinner() {
  return <span className="spinner" aria-hidden="true" />
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status.replaceAll('_', ' ').toLowerCase()
}

function statusClass(status: string): string {
  return `pill status-${status.toLowerCase()}`
}

function Login({ onSuccess }: { onSuccess: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(email, password)
      onSuccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login-shell">
      <form className="login-card" onSubmit={handleSubmit}>
        <div className="brand-mark">Flare</div>
        <h1>Reviewer sign in</h1>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {error && <div className="error-banner">{error}</div>}
        <button className="primary" type="submit" disabled={busy}>
          {busy && <Spinner />}
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </main>
  )
}

function Detail({
  incident,
  related,
  onReviewed,
  onClose,
}: {
  incident: IncidentDetail
  related: RelatedIncident[]
  onReviewed: (updated: IncidentDetail) => void
  onClose: () => void
}) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState<Decision | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setNote('')
    setError(null)
  }, [incident.id])

  async function review(decision: Decision) {
    setBusy(decision)
    setError(null)
    try {
      const updated = await submitReview(incident.id, decision, note)
      setNote('')
      onReviewed(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review failed')
    } finally {
      setBusy(null)
    }
  }

  const fields: { label: string; value: string }[] = [
    { label: 'Category', value: incident.category_label },
    { label: 'Location', value: incident.location_text || '—' },
    { label: 'Observed', value: formatDate(incident.observed_at) },
    { label: 'Still happening', value: incident.ongoing_status },
    { label: 'Impact observed', value: incident.impact_observed || '—' },
    {
      label: 'Evidence available',
      value:
        incident.evidence_available === null
          ? 'Not stated'
          : incident.evidence_available
            ? 'Yes'
            : 'No',
    },
    {
      label: 'Follow-up requested',
      value:
        incident.follow_up_preference === null
          ? 'Not stated'
          : incident.follow_up_preference
            ? 'Yes'
            : 'No',
    },
  ]

  return (
    <section className="detail" aria-label="Incident detail">
      <header className="detail-head">
        <div>
          <div className="eyebrow">{incident.reference}</div>
          <h2>{incident.category_label}</h2>
          <div className="detail-meta">
            <span className={statusClass(incident.status)}>{statusLabel(incident.status)}</span>
            <span className="muted">Received {formatDate(incident.created_at)}</span>
            {incident.confidence !== null && (
              <span className="pill">{Math.round(incident.confidence * 100)}% confidence</span>
            )}
          </div>
        </div>
        <button className="ghost" onClick={onClose}>
          <span className="back-label">← Back</span>
          <span className="close-label">Close</span>
        </button>
      </header>

      <div className="detail-body">
        <blockquote className="description">{incident.description}</blockquote>

        {incident.missing_fields.length > 0 && (
          <div className="notice warn">
            <strong>Missing information:</strong>{' '}
            {incident.missing_fields.map((field) => field.replaceAll('_', ' ')).join(', ')}
          </div>
        )}

        <h3>Extracted fields</h3>
        <dl className="field-grid">
          {fields.map((field) => (
            <div key={field.label}>
              <dt>{field.label}</dt>
              <dd>{field.value}</dd>
            </div>
          ))}
        </dl>

        <h3>Call transcript</h3>
        {incident.transcript.length === 0 ? (
          <p className="muted">No transcript was recorded for this report.</p>
        ) : (
          <ol className="transcript">
            {incident.transcript.map((turn, index) => (
              <li key={index} className={turn.role === 'user' ? 'turn caller' : 'turn agent'}>
                <div className="turn-meta">
                  <span>{turn.role === 'user' ? 'Caller' : 'Flare agent'}</span>
                  <time>{formatTime(turn.at)}</time>
                  {turn.interrupted && <span className="pill status-under_review">interrupted</span>}
                </div>
                <p>{turn.text}</p>
              </li>
            ))}
          </ol>
        )}

        <h3>Possibly related reports</h3>
        <p className="muted small">
          Suggestions only. Reports are never merged automatically.
        </p>
        {related.length === 0 ? (
          <p className="muted">No related reports above the similarity threshold.</p>
        ) : (
          <ul className="related-list">
            {related.map((item) => (
              <li key={item.id}>
                <div className="related-head">
                  <strong>{item.reference}</strong>
                  <span className={statusClass(item.status)}>{statusLabel(item.status)}</span>
                  <span className="muted small">
                    {Math.round(item.similarity * 100)}% match · {item.relation_type}
                  </span>
                </div>
                <p>{item.description}</p>
                <div className="muted small">
                  {item.category_label} · {item.location_text}
                </div>
              </li>
            ))}
          </ul>
        )}

        <Suspense fallback={<div className="voice-assist muted small">Loading voice assist…</div>}>
          <VoiceAssist
            incident={incident}
            onInsertNote={(text) =>
              setNote((prev) => (prev.trim() ? `${prev.trimEnd()}\n${text}` : text))
            }
          />
        </Suspense>

        <h3>Review</h3>
        {incident.review_actions.length > 0 && (
          <ul className="history">
            {incident.review_actions.map((action, index) => (
              <li key={index}>
                <strong>{action.decision.replaceAll('_', ' ')}</strong> by {action.reviewer}
                <span className="muted small"> · {formatDate(action.created_at)}</span>
                {action.note && <p>{action.note}</p>}
              </li>
            ))}
          </ul>
        )}
        <label className="note-field">
          Review note
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={3}
            placeholder="What did you check, and why is this the right decision?"
          />
        </label>
        {error && <div className="error-banner">{error}</div>}
        <div className="review-actions">
          {DECISION_OPTIONS.map((option) => (
            <button
              key={option.value}
              className={`decision decision-${option.value}`}
              onClick={() => review(option.value)}
              disabled={busy !== null}
              title={option.hint}
            >
              {busy === option.value && <Spinner />}
              {option.label}
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}

export default function App() {
  const [authenticated, setAuthenticated] = useState<boolean>(() => Boolean(storedToken()))
  const [email, setEmail] = useState<string | null>(() => storedEmail())
  const [statusFilter, setStatusFilter] = useState('PENDING_REVIEW')
  const [incidents, setIncidents] = useState<IncidentSummary[]>([])
  const [listError, setListError] = useState<string | null>(null)
  const [loadingList, setLoadingList] = useState(false)
  const [selected, setSelected] = useState<IncidentDetail | null>(null)
  const [related, setRelated] = useState<RelatedIncident[]>([])
  const [detailError, setDetailError] = useState<string | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [pullDistance, setPullDistance] = useState(0)
  const [pullState, setPullState] = useState<'idle' | 'pulling' | 'ready' | 'refreshing'>('idle')
  const queueRef = useRef<HTMLElement | null>(null)
  const detailPaneRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    let active: HTMLElement | null = null
    const clear = (el: HTMLElement | null) => {
      if (!el) return
      el.style.removeProperty('--tx')
      el.style.removeProperty('--ty')
    }
    const onMove = (e: PointerEvent) => {
      if (e.pointerType !== 'mouse') return
      const el = (e.target as HTMLElement | null)?.closest('button') ?? null
      if (el?.closest('.voice-assist')) {
        clear(active)
        active = null
        return
      }
      if (el !== active) clear(active)
      active = el
      if (!el || (el as HTMLButtonElement).disabled) return
      const r = el.getBoundingClientRect()
      const x = e.clientX - r.left
      const y = e.clientY - r.top
      const pull = el.classList.contains('incident-card') ? 0 : 6
      el.style.setProperty('--mx', `${x}px`)
      el.style.setProperty('--my', `${y}px`)
      el.style.setProperty('--tx', `${(x / r.width - 0.5) * pull}px`)
      el.style.setProperty('--ty', `${(y / r.height - 0.5) * pull}px`)
    }
    const onLeave = () => {
      clear(active)
      active = null
    }
    document.addEventListener('pointermove', onMove)
    document.addEventListener('pointerleave', onLeave)
    return () => {
      document.removeEventListener('pointermove', onMove)
      document.removeEventListener('pointerleave', onLeave)
    }
  }, [])

  const refreshList = useCallback(async () => {
    setLoadingList(true)
    setListError(null)
    try {
      setIncidents(await listIncidents(statusFilter))
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not load reports'
      setListError(message)
      if (!storedToken()) setAuthenticated(false)
    } finally {
      setLoadingList(false)
    }
  }, [statusFilter])

  useEffect(() => {
    if (authenticated) void refreshList()
  }, [authenticated, refreshList])

  useEffect(() => {
    if (!authenticated || selected) {
      setPullDistance(0)
      setPullState('idle')
    }
  }, [authenticated, selected])

  useEffect(() => {
    if (!authenticated || selected) return
    const queue = queueRef.current
    if (!queue || !window.matchMedia('(max-width: 820px)').matches) return

    let tracking = false
    let refreshing = false
    let startY = 0
    let distance = 0

    const reset = () => {
      distance = 0
      setPullDistance(0)
      setPullState('idle')
    }

    const onTouchStart = (event: TouchEvent) => {
      if (refreshing || event.touches.length !== 1 || window.scrollY > 0) return
      tracking = true
      startY = event.touches[0].clientY
      distance = 0
    }

    const onTouchMove = (event: TouchEvent) => {
      if (!tracking) return
      const delta = event.touches[0].clientY - startY
      if (delta <= 0 || window.scrollY > 0) {
        tracking = false
        reset()
        return
      }
      if (event.cancelable) event.preventDefault()
      distance = Math.min(PULL_MAX, Math.round(delta * 0.6))
      setPullDistance(distance)
      setPullState(distance >= PULL_THRESHOLD ? 'ready' : 'pulling')
    }

    const finish = (cancelled: boolean) => {
      if (!tracking) return
      tracking = false
      if (cancelled || distance < PULL_THRESHOLD) {
        reset()
        return
      }
      refreshing = true
      setPullState('refreshing')
      setPullDistance(PULL_REFRESH_HEIGHT)
      void refreshList().finally(() => {
        refreshing = false
        reset()
      })
    }

    const onTouchEnd = () => finish(false)
    const onTouchCancel = () => finish(true)

    queue.addEventListener('touchstart', onTouchStart, { passive: true })
    queue.addEventListener('touchmove', onTouchMove, { passive: false })
    queue.addEventListener('touchend', onTouchEnd, { passive: true })
    queue.addEventListener('touchcancel', onTouchCancel, { passive: true })
    return () => {
      queue.removeEventListener('touchstart', onTouchStart)
      queue.removeEventListener('touchmove', onTouchMove)
      queue.removeEventListener('touchend', onTouchEnd)
      queue.removeEventListener('touchcancel', onTouchCancel)
    }
  }, [authenticated, selected, refreshList])

  async function openIncident(id: string) {
    setDetailError(null)
    setLoadingDetail(true)
    setRelated([])
    try {
      const detail = await getIncident(id)
      setSelected(detail)
      detailPaneRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
      window.scrollTo({ top: 0, behavior: 'smooth' })
      try {
        setRelated(await getRelated(id))
      } catch {
        setRelated([])
      }
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Could not load report')
    } finally {
      setLoadingDetail(false)
    }
  }

  function handleReviewed(updated: IncidentDetail) {
    setSelected(updated)
    void refreshList()
  }

  function signOut() {
    void logout()
    setAuthenticated(false)
    setSelected(null)
    setIncidents([])
  }

  if (!authenticated) {
    return (
      <Login
        onSuccess={() => {
          setEmail(storedEmail())
          setAuthenticated(true)
        }}
      />
    )
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark small">Flare</span>
          <span className="muted small">Incident review</span>
        </div>
        <div className="topbar-right">
          <span className="muted small">{email}</span>
          <button
            className="ghost signout-button"
            onClick={signOut}
            aria-label="Sign out"
            title="Sign out"
          >
            <svg
              className="signout-icon"
              viewBox="0 0 24 24"
              width="20"
              height="20"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
              focusable="false"
            >
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
              <polyline points="16 17 21 12 16 7" />
              <line x1="21" x2="9" y1="12" y2="12" />
            </svg>
            <span className="signout-label">Sign out</span>
          </button>
        </div>
      </header>

      <div className={`workspace ${selected ? 'has-detail' : ''}`}>
        <aside className="queue" ref={queueRef}>
          <div
            className={`pull-indicator pull-${pullState}${pullState !== 'idle' ? ' visible' : ''}${pullState === 'pulling' || pullState === 'ready' ? ' dragging' : ''}`}
            style={{ height: pullState === 'idle' ? 0 : pullDistance }}
            role="status"
            aria-live="polite"
            aria-hidden={pullState === 'idle'}
          >
            {pullState === 'refreshing' ? (
              <>
                <span className="pull-spinner" aria-hidden="true" />
                <span>Refreshing reports…</span>
              </>
            ) : pullState !== 'idle' ? (
              <>
                <svg
                  className={`pull-icon${pullState === 'ready' ? ' ready' : ''}`}
                  viewBox="0 0 24 24"
                  width="16"
                  height="16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                  focusable="false"
                >
                  <path d="M12 5v14" />
                  <path d="m19 12-7 7-7-7" />
                </svg>
                <span>{pullState === 'ready' ? 'Release to refresh' : 'Pull to refresh'}</span>
              </>
            ) : null}
          </div>
          <div className="queue-head">
            <div className="queue-title">
              <h1>Reports</h1>
              <span className="pill">{incidents.length}</span>
            </div>
            <button
              className="ghost refresh-button"
              onClick={() => void refreshList()}
              disabled={loadingList}
            >
              {loadingList && <Spinner />}
              {loadingList ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
          <div className="filters" role="tablist" aria-label="Filter by status">
            {STATUS_FILTERS.map((filter) => (
              <button
                key={filter.value}
                role="tab"
                aria-selected={statusFilter === filter.value}
                className={statusFilter === filter.value ? 'filter active' : 'filter'}
                onClick={() => setStatusFilter(filter.value)}
              >
                <span className="filter-label-full">{filter.label}</span>
                <span className="filter-label-short">{filter.shortLabel}</span>
              </button>
            ))}
          </div>
          {listError && <div className="error-banner">{listError}</div>}
          {detailError && <div className="error-banner">{detailError}</div>}
          {loadingList && incidents.length === 0 ? (
            <div className="loading-center">
              <Spinner />
              <span className="muted small">Loading reports…</span>
            </div>
          ) : incidents.length === 0 ? (
            <div className="empty empty-state">
              <div className="empty-anim" aria-hidden="true">
                <span className="empty-ring" />
                <svg className="empty-icon" viewBox="0 0 48 48" width="44" height="44" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M10 20a14 14 0 0 1 28 0v8l4 5H6l4-5v-8Z" />
                  <path d="M20 38a4 4 0 0 0 8 0" />
                </svg>
              </div>
              <p className="empty-title">No reports here</p>
              <p className="muted small">Reports matching this filter will appear here.</p>
            </div>
          ) : (
            <ul className="incident-list">
              {incidents.map((incident) => (
                <li key={incident.id}>
                  <button
                    className={selected?.id === incident.id ? 'incident-card selected' : 'incident-card'}
                    onClick={() => void openIncident(incident.id)}
                  >
                    <div className="card-top">
                      <span className="eyebrow">{incident.reference}</span>
                      <span className={statusClass(incident.status)}>
                        {statusLabel(incident.status)}
                      </span>
                    </div>
                    <div className="card-category">{incident.category_label}</div>
                    <p className="card-description">{incident.description}</p>
                    <div className="card-meta muted small">
                      {incident.location_text} · {formatDate(incident.created_at)}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <main className="detail-pane" ref={detailPaneRef}>
          {loadingDetail ? (
            <div className="empty-detail muted">
              <Spinner />
              <p>Loading report…</p>
            </div>
          ) : selected ? (
            <Detail
              incident={selected}
              related={related}
              onReviewed={handleReviewed}
              onClose={() => setSelected(null)}
            />
          ) : (
            <div className="empty-detail has-art muted">
              <div className="detail-empty-art" aria-hidden="true">
                <span className="signal-ring" />
                <span className="signal-ring" />
                <span className="signal-ring" />
                <div className="signal-core">
                  <span className="brand-mark large">Flare</span>
                </div>
              </div>
              <p className="empty-detail-title">
                Select a report to inspect the transcript and review it.
              </p>
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
