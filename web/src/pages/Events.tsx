import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { fetchEvents, type EventSummary } from '../api'
import { EmptyState, ErrorState, fmtDateTime, LoadingState } from '../components/StateBlocks'

export function EventsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [events, setEvents] = useState<EventSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState(searchParams.get('q') || '')
  const [statusFilter, setStatusFilter] = useState(searchParams.get('status') || '')

  useEffect(() => {
    let cancelled = false
    fetchEvents(100)
      .then((r) => {
        if (cancelled) return
        const sorted = [...(r.events || [])].sort((a, b) => {
          const ta =
            Date.parse(a.sort_time || a.event_time || a.window_end || a.window_start || '') || 0
          const tb =
            Date.parse(b.sort_time || b.event_time || b.window_end || b.window_start || '') || 0
          return tb - ta
        })
        setEvents(sorted)
        setError(null)
        setLoading(false)
      })
      .catch((e: Error) => {
        if (cancelled) return
        setError(e.message)
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const statuses = useMemo(() => {
    const s = new Set<string>()
    for (const ev of events) {
      if (ev.status) s.add(ev.status)
    }
    return Array.from(s).sort()
  }, [events])

  const filtered = useMemo(() => {
    const term = q.trim().toLowerCase()
    return events.filter((ev) => {
      if (statusFilter && ev.status !== statusFilter) return false
      if (term) {
        const hay = `${ev.title || ''} ${ev.id || ''} ${ev.status || ''}`.toLowerCase()
        if (!hay.includes(term)) return false
      }
      return true
    })
  }, [events, q, statusFilter])

  function updateFilter(nextQ: string, nextStatus: string) {
    setQ(nextQ)
    setStatusFilter(nextStatus)
    const next = new URLSearchParams(searchParams)
    if (nextQ) next.set('q', nextQ)
    else next.delete('q')
    if (nextStatus) next.set('status', nextStatus)
    else next.delete('status')
    setSearchParams(next, { replace: true })
  }

  return (
    <div className="intel-page">
      <div className="v2-finding-card">
        <div className="intel-filter-bar">
          <input
            type="search"
            placeholder="搜索事件标题或 ID…"
            value={q}
            onChange={(e) => updateFilter(e.target.value, statusFilter)}
            style={{ minWidth: '240px', flex: '1 1 240px' }}
          />
          <select
            value={statusFilter}
            onChange={(e) => updateFilter(q, e.target.value)}
            aria-label="按事件状态筛选"
          >
            <option value="">全部状态</option>
            {statuses.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
          {(q || statusFilter) && (
            <button
              type="button"
              className="gni-btn-secondary"
              onClick={() => updateFilter('', '')}
            >
              重置筛选
            </button>
          )}
        </div>
        <div className="muted small">
          共 {filtered.length} 个事件（按事件时间倒序；事件时间未知时明确标示，不以发布时间伪造）
        </div>
      </div>

      {error && <ErrorState error={error} />}
      {!error && loading && <LoadingState label="加载事件列表…" />}
      {!error && !loading && filtered.length === 0 && (
        <EmptyState
          title="无匹配事件"
          detail="请放宽筛选条件，或运行事件聚类任务。"
        />
      )}

      {!error && !loading && filtered.length > 0 && (
        <div className="v2-event-list">
          {filtered.map((e) => {
            const hasActual = Boolean(e.event_time)
            const displayTime = e.event_time || e.sort_time || e.window_end || e.window_start
            return (
              <article key={e.id} className="v2-event-card">
                <div className="v2-event-head">
                  <Link to={`/events/${e.id}`} className="v2-event-title">
                    {e.title}
                  </Link>
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                    {e.status && <span className="v2-badge v2-badge-inference">{e.status}</span>}
                    {!hasActual && displayTime && (
                      <span className="v2-badge v2-badge-hypothesis">Publication Proxy</span>
                    )}
                  </div>
                </div>
                <div className="v2-event-meta">
                  <span>
                    事件时间：{displayTime ? fmtDateTime(displayTime) : '未知'}
                  </span>
                  <span>关联文章：{e.article_count ?? 0} 篇</span>
                  {e.window_end && <span>最近报道：{fmtDateTime(e.window_end)}</span>}
                </div>
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
