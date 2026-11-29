import type {
  CanonicalAssessment,
  DailyReport,
  EvidenceRef,
  PeriodReport,
  V1StatsByScope,
} from '../../api'
import type { ExecutiveJudgmentItem, GenericEvidenceRef, KeyWatchlistItem } from '../../apiV2'

type CanonicalFinding = NonNullable<CanonicalAssessment['key_findings']>[number]

export type ResearchFindingVM = {
  id: string
  title: string
  classification: string
  importance?: string
  confidence?: string
  conclusion: string
  observation?: string
  context?: string
  interpretation?: string
  researchRelevance?: {
    domains?: string[]
    relevance_explanation?: string
    transmission_channels?: string[]
  } | null
  evidenceRefs: EvidenceRef[]
  counterEvidence: Array<{
    title?: string
    source_name?: string
    country_code?: string
    china_stance?: string
    article_id?: string
  }>
  watchItems: string[]
  drilldownHref?: string
}

export type MetricItemVM = {
  label: string
  value: string
  sub?: string
}

export function todayShanghaiDate(): string {
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date())
    const y = parts.find((p) => p.type === 'year')?.value
    const m = parts.find((p) => p.type === 'month')?.value
    const d = parts.find((p) => p.type === 'day')?.value
    if (y && m && d) return `${y}-${m}-${d}`
  } catch {
    // fallback below
  }
  return new Date().toISOString().slice(0, 10)
}

export function currentShanghaiMonth(): string {
  return todayShanghaiDate().slice(0, 7)
}

export function shiftMonth(ym: string, delta: number): string {
  const [y, m] = ym.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1 + delta, 1))
  return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, '0')}`
}

export function shiftDay(ymd: string, deltaDays: number): string {
  const [y, m, d] = ymd.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays))
  return dt.toISOString().slice(0, 10)
}

export function normalizeEvidenceRefs(
  refs?: Array<EvidenceRef | GenericEvidenceRef | Record<string, unknown>> | null,
): EvidenceRef[] {
  if (!Array.isArray(refs)) return []
  const out: EvidenceRef[] = []
  const seen = new Set<string>()
  for (const r of refs) {
    if (!r || typeof r !== 'object') continue
    const rec = r as Record<string, unknown>
    const refId = String(rec.ref_id || rec.article_id || rec.event_id || '').trim()
    if (!refId || seen.has(refId)) continue
    seen.add(refId)
    out.push({
      type: String(rec.type || (rec.event_id ? 'event' : 'article')),
      ref_id: refId,
      label: String(rec.label || rec.title || rec.source_name || refId),
      url: typeof rec.url === 'string' ? rec.url : null,
    })
  }
  return out
}

export function findingFromCanonical(f: CanonicalFinding, idx: number, prefix = 'f'): ResearchFindingVM {
  const obsText =
    typeof f.observation === 'object' && f.observation
      ? f.observation.description
      : undefined
  const ctxParts: string[] = []
  if (f.context?.historical_comparison) ctxParts.push(f.context.historical_comparison)
  if (f.context?.baseline) ctxParts.push(f.context.baseline)

  const interpText =
    typeof f.interpretation === 'object' && f.interpretation
      ? f.interpretation.description
      : typeof f.interpretation === 'string'
        ? f.interpretation
        : f.reasoning || undefined

  const counter = ((f.counter_evidence || []) as Array<unknown>)
    .filter((c): c is Record<string, unknown> => Boolean(c && typeof c === 'object'))
    .map((c: Record<string, unknown>) => ({
      title: String(c.title || c.description || c.summary || '').trim(),
      source_name: c.source_name ? String(c.source_name) : undefined,
      country_code: c.country_code ? String(c.country_code) : undefined,
      china_stance: c.china_stance ? String(c.china_stance) : undefined,
      article_id: c.article_id ? String(c.article_id) : undefined,
    }))
    .filter((c) => c.title)

  const watchItems = ((f.watch_items || []) as Array<unknown>)
    .map((w: unknown) =>
      typeof w === 'string'
        ? w
        : String((w as Record<string, unknown>)?.signal || (w as Record<string, unknown>)?.title || ''),
    )
    .filter(Boolean)

  return {
    id: f.finding_id || `${prefix}-${idx}`,
    title: f.title || f.conclusion || '关键发现',
    classification: f.information_type || f.classification || 'Interpretation',
    importance: f.importance,
    confidence: f.confidence,
    conclusion: f.conclusion || obsText || '',
    observation: obsText,
    context: ctxParts.length > 0 ? ctxParts.join(' · ') : undefined,
    interpretation: interpText,
    researchRelevance: f.research_relevance || null,
    evidenceRefs: normalizeEvidenceRefs(f.evidence_refs),
    counterEvidence: counter,
    watchItems,
  }
}

export function findingFromJudgment(j: ExecutiveJudgmentItem, idx: number): ResearchFindingVM {
  return {
    id: j.finding_id || `ej-${idx}`,
    title: j.title,
    classification: j.information_type || j.classification || 'Interpretation',
    importance: j.importance,
    confidence: j.confidence,
    conclusion: j.conclusion || j.key_fact || '',
    observation: j.key_fact && j.key_fact !== j.conclusion ? j.key_fact : undefined,
    context: j.change_direction || undefined,
    researchRelevance: j.research_relevance || null,
    evidenceRefs: normalizeEvidenceRefs(j.evidence_refs),
    counterEvidence: [],
    watchItems: [],
  }
}

function textBigrams(text: string): Set<string> {
  const clean = text.toLowerCase().replace(/[\s，。、；：！？,.;:!?()（）【】[\]「」""''·—–-]+/g, '')
  const out = new Set<string>()
  for (let i = 0; i < clean.length - 1; i++) {
    out.add(clean.slice(i, i + 2))
  }
  return out
}

function isNearDuplicate(a: string, b: string): boolean {
  if (a === b) return true
  const ba = textBigrams(a)
  const bb = textBigrams(b)
  if (ba.size === 0 || bb.size === 0) return false
  let inter = 0
  for (const g of ba) {
    if (bb.has(g)) inter++
  }
  const union = ba.size + bb.size - inter
  return union > 0 && inter / union >= 0.45
}

export type EventAiInterpretation = {
  title?: string
  what_happened?: string
  country_differences?: string
  country_angles?: Array<{ country_id: string; angle: string }>
}

export function extractEventAnglesByEventId(
  assessments: Record<string, CanonicalAssessment> | undefined,
): Record<string, EventAiInterpretation> {
  const out: Record<string, EventAiInterpretation> = {}
  const details = (assessments?.event_analysis as unknown as Record<string, unknown> | undefined)?.details as
    | Record<string, unknown>
    | undefined
  const interps = Array.isArray(details?.event_interpretations)
    ? (details.event_interpretations as Array<Record<string, unknown>>)
    : []
  for (const item of interps) {
    const eid = String(item.event_id || '').trim()
    if (!eid) continue
    const rawAngles = Array.isArray(item.country_angles)
      ? (item.country_angles as Array<Record<string, unknown>>)
      : []
    const country_angles = rawAngles
      .map((a) => ({
        country_id: String(a.country_id || '').trim().toUpperCase(),
        angle: String(a.angle || '').trim(),
      }))
      .filter((a) => a.country_id && a.angle)
    out[eid] = {
      title: typeof item.title === 'string' && item.title.trim() ? item.title.trim() : undefined,
      what_happened: typeof item.what_happened === 'string' ? item.what_happened : undefined,
      country_differences:
        typeof item.country_differences === 'string' ? item.country_differences : undefined,
      country_angles: country_angles.length > 0 ? country_angles : undefined,
    }
  }
  return out
}

export function collectDeduplicatedFindings(
  judgments: ExecutiveJudgmentItem[] | undefined,
  assessments: Record<string, CanonicalAssessment> | undefined,
  taskOrder: string[],
  maxItems = 5,
): ResearchFindingVM[] {
  const out: ResearchFindingVM[] = []
  const seenKeys: string[] = []

  const pushUnique = (item: ResearchFindingVM) => {
    const key = (item.title || item.conclusion || item.id).trim().toLowerCase()
    if (!key) return
    if (seenKeys.some((prev) => isNearDuplicate(prev, key))) return
    seenKeys.push(key)
    out.push(item)
  }

  for (const [idx, j] of (judgments || []).entries()) {
    pushUnique(findingFromJudgment(j, idx))
    if (out.length >= maxItems) return out
  }

  for (const taskKey of taskOrder) {
    const task = assessments?.[taskKey]
    if (!task) continue
    for (const [idx, f] of (task.key_findings || []).entries()) {
      pushUnique(findingFromCanonical(f, idx, taskKey))
      if (out.length >= maxItems) return out
    }
  }
  return out
}

export function formatPctValue(rate: number | null | undefined): string {
  if (typeof rate !== 'number' || Number.isNaN(rate)) return '—'
  return `${(rate * 100).toFixed(1)}%`
}

export function formatDelta(v: number | null | undefined, suffix = ''): string {
  if (typeof v !== 'number' || Number.isNaN(v)) return '—'
  return `${v >= 0 ? '+' : ''}${v}${suffix}`
}

export function adaptDailyMetrics(data: DailyReport): MetricItemVM[] {
  const g = data.sections.v1_stats?.global
  const kpis = data.sections.summary?.kpis
  const comp = data.sections.summary?.comparisons

  const articleCount = g?.article_count ?? kpis?.china_articles ?? data.article_count ?? 0
  const deltaY = comp?.vs_yesterday?.delta
  const delta7 = comp?.vs_7d_avg?.delta
  const classified =
    g != null ? (g.positive_count || 0) + (g.neutral_count || 0) + (g.negative_count || 0) : 0
  const unclassified = g?.unclassified_count ?? 0
  const reportingSources = kpis?.reporting_sources ?? kpis?.sources_cited ?? 0
  const activeSources = data.connected?.active_sources ?? data.sections.overview_stats?.crawl_summary?.active_sources
  const reportingCountries = kpis?.reporting_countries ?? 0
  const connectedCountries = data.connected?.countries ?? data.country_scope?.length ?? 0

  return [
    {
      label: '涉华文章量 (Article Count)',
      value: String(articleCount),
      sub: `较昨日 ${formatDelta(deltaY)} · 较7日均 ${formatDelta(delta7)}`,
    },
    {
      label: '立场覆盖率 (Stance Coverage)',
      value: formatPctValue(g?.stance_coverage_rate),
      sub: `已分类 ${classified} · Unclassified ${unclassified}`,
    },
    {
      label: '报道信源 / 国家覆盖',
      value: `${reportingSources}${activeSources != null ? ` / ${activeSources}` : ''}`,
      sub: `活跃报道国家 ${reportingCountries} / 接入 ${connectedCountries}`,
    },
    {
      label: '重点事件数',
      value: String((data.sections.major_events || []).length),
      sub: `高重要 ${kpis?.major_events ?? 0} · 新发现 ${kpis?.new_events ?? 0}`,
    },
  ]
}

export function adaptDailyWatchlist(data: DailyReport): KeyWatchlistItem[] {
  const pkgWatch = data.report_package?.key_watchlist || []
  if (pkgWatch.length > 0) return pkgWatch

  const outlook = data.assessments?.outlook_assessment || data.assessments?.risk_signal_assessment
  const detailsSignals = (outlook?.details?.outlook_signals as Array<Record<string, unknown>> | undefined) || []
  if (detailsSignals.length > 0) {
    return detailsSignals.slice(0, 5).map((item, idx) => ({
      id: `outlook-${idx}`,
      observation_object: String(item.observation_object || item.title || item.signal || '观察项'),
      signal: String(item.signal || ''),
      signal_state: String(item.signal_state || 'unconfirmed'),
      time_certainty: String(item.time_certainty || 'undated'),
      expected_time: String(item.expected_time || ''),
      potential_trigger: String(item.potential_trigger || item.trigger_condition || ''),
      invalidation_condition: String(item.invalidation_condition || ''),
      alternative_scenario: String(item.alternative_scenario || item.alternative_explanation || ''),
    }))
  }

  return (data.sections.ops?.follow_ups || []).slice(0, 5).map((fu, idx) => ({
    id: `ops-${idx}`,
    observation_object: fu.title || '跟踪项',
    signal: fu.action || '',
    time_certainty: 'undated',
  }))
}

export function adaptPeriodMetrics(data: PeriodReport, cadence: 'weekly' | 'monthly'): MetricItemVM[] {
  const sections = (data.sections || {}) as Record<string, unknown>
  const v1 = (sections.v1_stats || {}) as V1StatsByScope
  const g = v1.global
  const summaryObj = (sections.summary || {}) as Record<string, unknown>
  const kpis = (summaryObj.kpis || {}) as Record<string, unknown>
  const srcConc = (sections.source_concentration || {}) as Record<string, unknown>
  const majorEvents = Array.isArray(sections.major_events) ? sections.major_events : []

  const articleCount = g?.article_count ?? data.article_count ?? 0
  const deltaVal =
    typeof kpis.delta === 'number'
      ? kpis.delta
      : typeof kpis.delta_articles === 'number'
        ? kpis.delta_articles
        : undefined
  const momPct = typeof kpis.mom_growth_pct === 'number' ? kpis.mom_growth_pct : undefined
  const classified =
    g != null ? (g.positive_count || 0) + (g.neutral_count || 0) + (g.negative_count || 0) : 0
  const unclassified = g?.unclassified_count ?? 0
  const countriesCount = (v1.countries || []).filter((c) => c.article_count > 0).length
  const sourcesUnique = typeof srcConc.unique_sources === 'number' ? srcConc.unique_sources : undefined
  const top1Share = typeof srcConc.top1_share_pct === 'number' ? srcConc.top1_share_pct : undefined
  const eventsCount = majorEvents.length

  return [
    {
      label: cadence === 'weekly' ? '本周涉华文章量' : '本期涉华文章量',
      value: String(articleCount),
      sub:
        momPct !== undefined
          ? `环比 ${formatDelta(momPct, '%')}`
          : deltaVal !== undefined
            ? `较上期 ${formatDelta(deltaVal)} 篇`
            : '文章级去重统计',
    },
    {
      label: '立场覆盖率 (Stance Coverage)',
      value: formatPctValue(g?.stance_coverage_rate),
      sub: `已分类 ${classified} · Unclassified ${unclassified}`,
    },
    {
      label: '报道国家 / 活跃信源',
      value: `${countriesCount}${sourcesUnique != null ? ` / ${sourcesUnique}` : ''}`,
      sub:
        top1Share !== undefined
          ? `Top1 信源占比 ${top1Share}%`
          : '按信源所属国家统计',
    },
    {
      label: '重点追踪事件',
      value: String(eventsCount),
      sub: cadence === 'weekly' ? '含事件演化阶段分类' : '月度回顾窗口事件',
    },
  ]
}
