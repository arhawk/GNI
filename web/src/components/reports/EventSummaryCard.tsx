import { Link } from 'react-router-dom'
import { useEvidenceDrawer } from '../EvidenceContext'
import { fmtDateTime } from '../StateBlocks'

export type EventSummaryItem = {
  event_id: string
  title: string
  event_time?: string | null
  event_time_basis?: string | null
  analysis_stage?: string | null
  risk_level?: string | null
  overview_text?: string | null
  article_count?: number
  country_count?: number
  source_count?: number
  countries?: string[]
  evidence?: Array<{
    article_id: string
    title?: string | null
    source_id?: string | null
    source_name?: string | null
    country_id?: string | null
    published_at?: string | null
  }>
}

function eventTimeLabel(eventTime?: string | null, basis?: string | null): { text: string; isProxy: boolean } {
  if (!eventTime) return { text: '事件时间未知（未以发布时间替代）', isProxy: false }
  const formatted = fmtDateTime(eventTime)
  if (basis === 'proxy_published_at' || basis === 'publication_proxy') {
    return { text: `${formatted}（Publication Proxy）`, isProxy: true }
  }
  return { text: `${formatted}（实际事件时间）`, isProxy: false }
}

export function EventSummaryCard({
  event,
  returnContextPath,
}: {
  event: EventSummaryItem
  returnContextPath?: string
}) {
  const { openEvidence } = useEvidenceDrawer()
  const timeInfo = eventTimeLabel(event.event_time, event.event_time_basis)
  const countries = event.countries || []
  const repEvidence = (event.evidence || []).slice(0, 3)

  return (
    <article className="v2-event-card">
      <div className="v2-event-head">
        <div>
          <Link
            to={`/events/${event.event_id}${returnContextPath ? `?from=${encodeURIComponent(returnContextPath)}` : ''}`}
            className="v2-event-title"
          >
            {event.title}
          </Link>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
          {event.analysis_stage && (
            <span className="v2-badge v2-badge-inference">{event.analysis_stage}</span>
          )}
          {event.risk_level === 'high' && (
            <span className="v2-badge v2-badge-danger">高关注</span>
          )}
          {timeInfo.isProxy && (
            <span className="v2-badge v2-badge-hypothesis">Publication Proxy</span>
          )}
        </div>
      </div>

      <div className="v2-event-meta">
        <span>时间：{timeInfo.text}</span>
        <span>关联文章：{event.article_count ?? 0} 篇</span>
        <span>涉及国家：{countries.length > 0 ? countries.join('、') : `${event.country_count ?? 0} 国`}</span>
        {event.source_count != null && <span>信源：{event.source_count} 个</span>}
      </div>

      {event.overview_text && (
        <p className="muted small" style={{ margin: 0 }}>
          {event.overview_text}
        </p>
      )}

      {repEvidence.length > 0 && (
        <div className="gni-ev-chips">
          {repEvidence.map((ev) => (
            <button
              key={ev.article_id}
              type="button"
              className="gni-ev-chip"
              onClick={() => openEvidence(ev.article_id, { title: event.title })}
            >
              <span className="gni-ev-chip-kind">{ev.country_id || 'ART'}</span>
              <span>{(ev.title || ev.article_id).slice(0, 56)}</span>
            </button>
          ))}
        </div>
      )}
    </article>
  )
}
