import type { CanonicalAssessment, DailyReport } from '../../api'
import type { DashboardPayload, GenericEvidenceRef } from '../../apiV2'
import { useEvidenceDrawer } from '../EvidenceContext'
import type { EventRiskRow } from '../tables'

export type MergedDailyEvent = EventRiskRow & {
  overview_text?: string
  evidence: Array<{
    article_id: string
    title: string | null
    country_id?: string | null
    source_id?: string | null
    url?: string | null
    sentiment?: string | null
    stance?: string | null
    published_at?: string | null
  }>
}

type ReportMajorEvent = DailyReport['sections']['major_events'][number]
type DashKeyDev = DashboardPayload['key_developments'][number]

/**
 * Merge DailyReport.sections.major_events (primary) with DashboardPayload.key_developments
 * strictly keyed by event_id.
 * - Report fields take priority; dashboard fills missing event_time, coverage/countries,
 *   overview_text, and representative_articles.
 * - Events present only in key_developments are preserved at the end (no silent drops).
 */
export function mergeDailyEvents(
  majorEvents: ReportMajorEvent[] = [],
  keyDevelopments: DashKeyDev[] = [],
): MergedDailyEvent[] {
  const dashById = new Map<string, DashKeyDev>()
  for (const d of keyDevelopments) {
    if (d?.event_id) dashById.set(d.event_id, d)
  }

  const seen = new Set<string>()
  const merged: MergedDailyEvent[] = []

  for (const ev of majorEvents) {
    if (!ev?.event_id || seen.has(ev.event_id)) continue
    seen.add(ev.event_id)
    const d = dashById.get(ev.event_id)
    const repEvidence = (ev.evidence && ev.evidence.length > 0 ? ev.evidence : d?.representative_articles) || []
    const covCountries =
      ev.coverage?.countries && ev.coverage.countries.length > 0
        ? ev.coverage.countries
        : d?.countries || []

    merged.push({
      ...ev,
      event_time: ev.event_time ?? d?.event_time ?? null,
      overview_text: ev.overview_text || d?.overview_text,
      coverage: {
        article_count: ev.coverage?.article_count ?? d?.article_count,
        country_count: ev.coverage?.country_count ?? d?.country_count,
        source_count: ev.coverage?.source_count ?? d?.source_count,
        countries: covCountries,
      },
      evidence: repEvidence,
    })
  }

  for (const d of keyDevelopments) {
    if (!d?.event_id || seen.has(d.event_id)) continue
    seen.add(d.event_id)
    merged.push({
      event_id: d.event_id,
      title: d.title,
      href: `/events/${d.event_id}`,
      event_time: d.event_time ?? null,
      event_type: d.event_type,
      primary_country: d.countries?.[0] ?? null,
      overview_text: d.overview_text,
      coverage: {
        article_count: d.article_count,
        country_count: d.country_count,
        source_count: d.source_count,
        countries: d.countries || [],
      },
      evidence: d.representative_articles || [],
    })
  }

  return merged
}

/**
 * Filter dashboard observed_facts that are exact duplicates of report anomalies
 * (matched by exact id/event_id or exact trimmed title+summary, never fuzzy title similarity).
 */
export function filterNewObservedFacts(
  anomalies: Array<Record<string, unknown>> = [],
  observedFacts: Array<Record<string, unknown>> = [],
): Array<Record<string, unknown>> {
  const existingIds = new Set<string>()
  const existingExactKeys = new Set<string>()

  for (const a of anomalies) {
    const id = a.id || a.event_id
    if (typeof id === 'string' && id) existingIds.add(id)
    const t = String(a.title || '').trim()
    const s = String(a.summary || '').trim()
    if (t) existingExactKeys.add(`${t}::${s}`)
  }

  const out: Array<Record<string, unknown>> = []
  const seen = new Set<string>()
  for (const f of observedFacts) {
    const id = f.id || f.event_id
    if (typeof id === 'string' && id && existingIds.has(id)) continue
    const t = String(f.title || f.statement || '').trim()
    const s = String(f.summary || '').trim()
    const key = `${t}::${s}`
    if (!t || existingExactKeys.has(key) || seen.has(key)) continue
    seen.add(key)
    out.push(f)
  }
  return out
}

/**
 * Filter dashboard analytical_inferences that are exact duplicates of findings already rendered
 * in OutlookSignalsPanel (matched by exact title + statement/conclusion).
 */
export function filterNewAnalyticalInferences(
  inferences: Array<Record<string, unknown>> = [],
  outlookAssessment?: CanonicalAssessment,
): Array<Record<string, unknown>> {
  const existingKeys = new Set<string>()
  for (const f of outlookAssessment?.key_findings || []) {
    const t = String(f.title || '').trim()
    const c = String(f.conclusion || '').trim()
    if (t) existingKeys.add(`${t}::${c}`)
  }
  const out: Array<Record<string, unknown>> = []
  const seen = new Set<string>()
  for (const item of inferences) {
    const t = String(item.title || '').trim()
    const s = String(item.statement || item.summary || item.conclusion || '').trim()
    const key = `${t}::${s}`
    if (!t && !s) continue
    if (existingKeys.has(key) || seen.has(key)) continue
    seen.add(key)
    out.push(item)
  }
  return out
}

export function VolumeTrendStrip({
  series,
  trendDays = 14,
}: {
  series?: Array<{ date: string; china_articles: number }> | null
  trendDays?: number
}) {
  const rows = series || []
  const maxTrend = Math.max(1, ...rows.map((d) => d.china_articles))

  return (
    <div style={{ marginTop: '0.85rem', marginBottom: '0.85rem' }}>
      <h3 style={{ margin: '0 0 0.45rem', fontSize: '0.92rem' }}>
        近 {trendDays} 日全球涉华报道量趋势（Article Count · published_at）
      </h3>
      {rows.length === 0 ? (
        <p className="muted small" style={{ margin: 0 }}>
          暂无历史趋势样本（趋势数据来自 /api/dashboard）
        </p>
      ) : (
        <div className="bars">
          {rows.map((d) => (
            <div className="bar-row" key={d.date}>
              <span className="bar-label">{d.date.slice(5)}</span>
              <div className="bar-track">
                <div
                  className="bar-fill"
                  style={{ width: `${Math.round((d.china_articles / maxTrend) * 100)}%` }}
                />
              </div>
              <span className="bar-n">{d.china_articles}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function EvidenceRefButtons({ refs }: { refs?: GenericEvidenceRef[] }) {
  const { openEvidence } = useEvidenceDrawer()
  if (!Array.isArray(refs) || refs.length === 0) return null
  const clickable = refs
    .slice(0, 4)
    .map((ref) => ({
      ref,
      rid: ref.evidence_id || ref.article_id || ref.ref_id || '',
    }))
    .filter((x) => Boolean(x.rid) && x.ref.type !== 'metric')
  if (clickable.length === 0) return null

  return (
    <div className="intel-chip-row">
      {clickable.map(({ ref, rid }, idx) => (
        <button
          key={`${rid}-${idx}`}
          type="button"
          className="intel-ev-btn"
          onClick={() => openEvidence(rid)}
        >
          证据: {ref.label || rid.slice(0, 12)}
        </button>
      ))}
    </div>
  )
}
