import { Link } from 'react-router-dom'
import type { EventAiInterpretation } from './reportAdapter'

export type EventHeatItem = {
  event_id: string
  title: string
  title_zh?: string | null
  total_articles: number
  importance_score?: number
  surging?: boolean
  daily_counts: number[]
}

export type EventHeatData = {
  window_start: string
  window_end: string
  dates: string[]
  items: EventHeatItem[]
}

function fmtShortDate(iso: string): string {
  return iso.length >= 10 ? iso.slice(5, 10) : iso
}

export function EventHeatCard({
  data,
  eventAiMap,
  title = '重点事件 · 事件热度追踪',
}: {
  data?: EventHeatData | null
  eventAiMap?: Record<string, EventAiInterpretation>
  title?: string
}) {
  const items = data?.items ?? []
  const dates = data?.dates ?? []
  if (!data || items.length === 0) return null

  const globalMax = Math.max(
    1,
    ...items.flatMap((it) => (Array.isArray(it.daily_counts) ? it.daily_counts : [])),
  )

  return (
    <div
      className="v2-finding-card"
      style={{
        padding: '14px 16px',
        background: '#fffdf9',
        border: '1px solid #e6e1d6',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          gap: '8px',
          marginBottom: '10px',
          paddingBottom: '6px',
          borderBottom: '1px solid #ece7dc',
        }}
      >
        <span
          style={{
            fontSize: '0.72rem',
            fontWeight: 700,
            letterSpacing: '0.08em',
            color: '#6b655a',
            textTransform: 'uppercase',
          }}
        >
          {title}
        </span>
        <span className="tabular-nums" style={{ fontSize: '0.74rem', color: '#78716c' }}>
          {fmtShortDate(data.window_start)} – {fmtShortDate(data.window_end)}
        </span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        {items.map((item, idx) => {
          const displayTitle = eventAiMap?.[item.event_id]?.title || item.title_zh || item.title
          const counts = item.daily_counts || []
          const rowMax = Math.max(1, ...counts, Math.ceil(globalMax * 0.4))
          return (
            <div
              key={item.event_id}
              style={{
                paddingTop: idx === 0 ? 0 : '8px',
                borderTop: idx === 0 ? 'none' : '1px solid #f0ece2',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'baseline',
                  justifyContent: 'space-between',
                  gap: '10px',
                  marginBottom: '6px',
                }}
              >
                <Link
                  to={`/events/${encodeURIComponent(item.event_id)}`}
                  style={{
                    fontSize: '0.86rem',
                    fontWeight: 600,
                    color: '#1e293b',
                    textDecoration: 'none',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    minWidth: 0,
                    flex: '1 1 auto',
                  }}
                  title={displayTitle}
                >
                  {displayTitle}
                </Link>
                <div
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '8px',
                    flexShrink: 0,
                  }}
                >
                  {item.surging && (
                    <span
                      style={{
                        fontSize: '0.66rem',
                        fontWeight: 700,
                        letterSpacing: '0.06em',
                        color: '#b45309',
                        background: '#fef3c7',
                        padding: '1px 6px',
                        borderRadius: '4px',
                      }}
                    >
                      升温
                    </span>
                  )}
                  <span
                    className="tabular-nums"
                    style={{ fontSize: '0.76rem', color: '#78716c', whiteSpace: 'nowrap' }}
                  >
                    {item.total_articles} 篇
                  </span>
                </div>
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  gap: dates.length <= 7 ? '6px' : '2px',
                  height: '32px',
                  width: '100%',
                  borderBottom: '1px solid #d6d3cd',
                  paddingBottom: '1px',
                }}
                aria-label={`${displayTitle} 每日报道热度`}
              >
                {counts.map((c, i) => {
                  const ratio = c > 0 ? Math.max(0.18, c / rowMax) : 0
                  const barHeight = c > 0 ? Math.max(5, Math.round(ratio * 28)) : 2
                  const bg =
                    c === 0
                      ? '#e7e3da'
                      : ratio >= 0.75
                        ? '#44403c'
                        : ratio >= 0.4
                          ? '#78716c'
                          : '#a8a29e'
                  const dayLabel = dates[i] || `Day ${i + 1}`
                  return (
                    <div
                      key={`${item.event_id}-${i}`}
                      title={`${dayLabel}：${c} 篇`}
                      style={{
                        flex: '1 1 0',
                        height: `${barHeight}px`,
                        background: bg,
                        borderRadius: '2px 2px 0 0',
                        minWidth: '2px',
                      }}
                    />
                  )
                })}
              </div>

              {dates.length > 0 && (
                <div
                  className="tabular-nums"
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    marginTop: '3px',
                    fontSize: '0.66rem',
                    color: '#a8a29e',
                  }}
                >
                  {dates.length <= 7 ? (
                    dates.map((d) => (
                      <span key={d} style={{ flex: '1 1 0', textAlign: 'center' }}>
                        {fmtShortDate(d)}
                      </span>
                    ))
                  ) : (
                    <>
                      <span>{fmtShortDate(dates[0])}</span>
                      <span>{fmtShortDate(dates[Math.floor(dates.length / 3)])}</span>
                      <span>{fmtShortDate(dates[Math.floor((dates.length * 2) / 3)])}</span>
                      <span>{fmtShortDate(dates[dates.length - 1])}</span>
                    </>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
