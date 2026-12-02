import { Link } from 'react-router-dom'
import { useEvidenceDrawer } from '../EvidenceContext'
import { fmtDateTime } from '../StateBlocks'
import type { EventAiInterpretation } from './reportAdapter'

export type EventCountryView = {
  country_id: string
  article_count: number
  dominant_sentiment?: string | null
  dominant_stance?: string | null
  frame?: string | null
  sample_articles?: Array<{
    article_id?: string | null
    title?: string | null
    source_name?: string | null
  }>
  href?: string
}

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
  by_country_views?: EventCountryView[]
  ai_interpretation?: EventAiInterpretation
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
  const countryViews = event.by_country_views || []
  const ai = event.ai_interpretation
  const angleByCountry = new Map<string, string>()
  for (const a of ai?.country_angles || []) {
    if (a.country_id && a.angle) angleByCountry.set(a.country_id.toUpperCase(), a.angle)
  }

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

      {(ai?.what_happened || event.overview_text) && (
        <p className="small" style={{ margin: '4px 0 0', lineHeight: 1.55 }}>
          {ai?.what_happened || event.overview_text}
        </p>
      )}

      {countryViews.length > 0 && (
        <div
          style={{
            marginTop: '10px',
            padding: '10px 12px',
            background: 'var(--bg-subtle, #f8fafc)',
            border: '1px solid var(--line, #e2e8f0)',
            borderRadius: '6px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
          }}
        >
          <div className="small" style={{ fontWeight: 600, color: 'var(--ink-2, #475569)' }}>
            各国媒体报道视角
          </div>
          {countryViews.map((cv) => {
            const cid = cv.country_id.toUpperCase()
            const aiAngle = angleByCountry.get(cid)
            const stance =
              cv.dominant_stance && cv.dominant_stance !== 'unknown' && cv.dominant_stance !== 'Unclassified'
                ? cv.dominant_stance
                : null
            return (
              <div
                key={cid}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '3px',
                  paddingTop: '4px',
                  borderTop: '1px dashed var(--line, #e2e8f0)',
                }}
              >
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px' }}>
                  <span className="v2-badge" style={{ fontWeight: 600 }}>
                    {cid}
                  </span>
                  <span className="muted small">{cv.article_count} 篇报道</span>
                  {stance && <span className="muted small">主立场：{stance}</span>}
                  {cv.frame && <span className="muted small">框架：{cv.frame}</span>}
                </div>
                {aiAngle && (
                  <p className="small" style={{ margin: '2px 0 0', lineHeight: 1.5 }}>
                    {aiAngle}
                  </p>
                )}
                {(cv.sample_articles || []).length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginTop: '2px' }}>
                    {(cv.sample_articles || []).map((sa, idx) =>
                      sa.article_id ? (
                        <button
                          key={sa.article_id}
                          type="button"
                          className="gni-ev-chip"
                          onClick={() => openEvidence(sa.article_id!, { title: event.title })}
                        >
                          <span className="gni-ev-chip-kind">{sa.source_name || cid}</span>
                          <span>{(sa.title || sa.article_id).slice(0, 56)}</span>
                        </button>
                      ) : (
                        <span key={idx} className="muted small">
                          · {sa.title}
                        </span>
                      ),
                    )}
                  </div>
                )}
              </div>
            )
          })}
          {ai?.country_differences && (
            <div
              className="small"
              style={{
                marginTop: '4px',
                paddingTop: '6px',
                borderTop: '1px solid var(--line, #e2e8f0)',
                color: 'var(--ink-2, #334155)',
              }}
            >
              <strong>跨国视角差异：</strong>
              {ai.country_differences}
            </div>
          )}
        </div>
      )}

      {countryViews.length === 0 && repEvidence.length > 0 && (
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
