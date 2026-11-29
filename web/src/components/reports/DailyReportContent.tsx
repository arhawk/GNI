import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import type { DailyReport } from '../../api'
import { EventInterpretationCards } from '../narrative/EventInterpretationCards'
import { formatDomainLabel } from '../narrative/IntelligenceHeader'
import { StanceMatrixTable } from '../tables/StanceMatrixTable'
import { EventHeatCard, type EventHeatData } from './EventHeatCard'
import { EventSummaryCard, type EventSummaryItem } from './EventSummaryCard'
import { ExecutiveJudgmentPanel } from './ExecutiveJudgmentPanel'
import { KeyMetricsStrip } from './KeyMetricsStrip'
import {
  adaptDailyMetrics,
  adaptDailyWatchlist,
  collectDeduplicatedFindings,
  extractEventAnglesByEventId,
  formatPctValue,
} from './reportAdapter'
import { ReportMethodologyAccordion } from './ReportMethodologyAccordion'
import { ResearchFindingCard } from './ResearchFindingCard'
import { StanceStackedBar, TrendLineChart } from './ReportVisualizations'

function timeCertaintyMeta(tc?: string): { text: string; cls: string } {
  switch ((tc || '').toLowerCase()) {
    case 'confirmed_date':
      return { text: '已确定时间', cls: 'v2-badge-fact' }
    case 'expected_window':
      return { text: '预计窗口', cls: 'v2-badge-forecast' }
    default:
      return { text: '尚无明确时间', cls: 'v2-badge-hypothesis' }
  }
}

const TRIGGER_ZH: Record<string, string> = {
  sanction: '制裁',
  sanctions: '制裁',
  probe: '调查',
  investigation: '调查',
  concern: '关切',
  concerns: '关切',
  threat: '威胁',
  military: '军事',
  ban: '禁令',
  export: '出口管制',
  espionage: '间谍活动',
  disinformation: '虚假信息',
}

const RISK_ZH: Record<string, string> = { high: '高风险', watch: '需关注' }

type AnomalyRecord = Record<string, unknown>

/** Chinese-first presentation for a deterministic anomaly item. English source headline is kept as secondary text. */
function describeAnomaly(
  rec: AnomalyRecord,
  eventAiMap: Record<string, { title?: string }>,
): { headline: string; detail: string; original: string } {
  const kind = String(rec.kind || '')
  const reasons = Array.isArray(rec.reasons) ? (rec.reasons as unknown[]).map((r) => String(r)) : []
  const original = typeof rec.title === 'string' ? rec.title : ''

  if (kind === 'event_anomaly') {
    const eid = String(rec.event_id || '')
    const zhTitle = eventAiMap[eid]?.title
    return {
      headline: zhTitle || '重点事件异动',
      detail: reasons.length > 0 ? `异动依据：${reasons.join('；')}` : '',
      original,
    }
  }

  if (kind === 'orphan_headline') {
    const triggers = reasons
      .filter((r) => r !== '指纹簇外敏感标题')
      .map((r) => TRIGGER_ZH[r.toLowerCase()] || r)
    const risk = RISK_ZH[String(rec.risk_level || '')]
    const parts = [
      triggers.length > 0 ? `涉及${triggers.join('、')}等敏感表述` : '含敏感表述',
      risk ? `（${risk}）` : '',
    ]
    return {
      headline: '未归入任何事件的敏感标题',
      detail: parts.join(''),
      original,
    }
  }

  return {
    headline: String(rec.title || rec.kind || '监测异动'),
    detail: rec.summary ? String(rec.summary) : '',
    original: '',
  }
}

export function DailyReportContent({
  data,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  data: DailyReport
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
}) {
  const s = data.sections
  const assessments = data.assessments || {}
  const returnPath = `/daily?date=${encodeURIComponent(data.period)}`

  const keyFindings = useMemo(() => {
    if ((assessments.overall_situation_assessment?.key_findings || []).length > 0) {
      return collectDeduplicatedFindings(undefined, assessments, ['overall_situation_assessment'], 5)
    }
    if ((assessments.event_analysis?.key_findings || []).length > 0) {
      return collectDeduplicatedFindings(undefined, assessments, ['event_analysis'], 5)
    }
    return collectDeduplicatedFindings(data.report_package?.executive_judgments, assessments, [], 5)
  }, [data.report_package?.executive_judgments, assessments])

  const metrics = useMemo(() => adaptDailyMetrics(data), [data])
  const watchlist = useMemo(() => adaptDailyWatchlist(data), [data])

  const primaryJudgment =
    assessments.overall_situation_assessment?.executive_summary ||
    s.summary?.judgment_text ||
    data.narratives?.executive ||
    s.summary?.overview_text ||
    ''

  const judgmentClass = assessments.overall_situation_assessment
    ? 'Interpretation'
    : 'Observation'

  const g = s.v1_stats?.global
  const evidenceScopeNote = `样本范围：${data.period} 涉华去重文章 ${g?.article_count ?? data.article_count ?? 0} 篇，覆盖 ${s.summary?.kpis?.reporting_countries ?? 0} 国 / ${s.summary?.kpis?.reporting_sources ?? 0} 信源，立场覆盖率 ${formatPctValue(g?.stance_coverage_rate)}。`

  const trendSeries = useMemo(() => {
    if (s.daily_volume_trend && s.daily_volume_trend.length > 0) {
      return s.daily_volume_trend.map((d) => ({ label: d.date, article_count: d.article_count }))
    }
    return data.visualizations?.trend_line?.series || []
  }, [s.daily_volume_trend, data.visualizations?.trend_line?.series])

  const eventAiMap = useMemo(() => extractEventAnglesByEventId(assessments), [assessments])

  const majorEvents: EventSummaryItem[] = useMemo(
    () =>
      (s.major_events || []).slice(0, 6).map((ev) => {
        const rec = ev as unknown as Record<string, unknown>
        return {
          event_id: ev.event_id,
          title: ev.title,
          event_time: ev.event_time,
          event_time_basis: typeof rec.event_time_basis === 'string' ? rec.event_time_basis : null,
          risk_level: ev.risk_level,
          overview_text: ev.overview_text,
          article_count: ev.coverage?.article_count ?? (typeof rec.article_count === 'number' ? rec.article_count : 0),
          country_count: ev.coverage?.country_count ?? 0,
          source_count: ev.coverage?.source_count,
          countries: ev.coverage?.countries || [],
          by_country_views: Array.isArray(rec.by_country_views)
            ? (rec.by_country_views as EventSummaryItem['by_country_views'])
            : undefined,
          ai_interpretation: eventAiMap[ev.event_id],
          evidence: ev.evidence || [],
        }
      }),
    [s.major_events, eventAiMap],
  )

  const anomalies = s.anomalies || []
  const riskAssessment = assessments.risk_signal_assessment || assessments.narrative_analysis
  const riskFindings = useMemo(
    () =>
      collectDeduplicatedFindings(
        undefined,
        assessments,
        ['risk_signal_assessment', 'narrative_analysis'],
        4,
      ),
    [assessments],
  )

  const changeAttribution = s.change_attribution
  const countryRows = (s.v1_stats?.countries || []).filter((c) => c.article_count > 0)
  const topicRows = (s.v1_stats?.topics || []).filter((t) => t.article_count > 0).slice(0, 8)

  return (
    <>
      {/* 1. Executive Judgment */}
      <ExecutiveJudgmentPanel
        judgment={primaryJudgment}
        classification={judgmentClass}
        evidenceScopeNote={evidenceScopeNote}
        riskBannerText={s.summary?.risk_banner?.text}
        riskHot={Boolean(s.summary?.risk_banner?.has_high_risk)}
        assessments={assessments}
        assessmentsMeta={data.assessments_meta}
        analyzing={analyzing}
        analyzeError={analyzeError}
        onGenerate={onGenerate}
        onRetryFailed={onRetryFailed}
      />

      {/* 2. Key Findings */}
      <section className="v2-section" aria-label="Key Findings">
        <div className="v2-section-head">
          <h2 className="v2-section-title">2 · Key Findings（关键发现）</h2>
          <span className="v2-section-sub">
            结论前置 · 严格区分 Observation / Interpretation / Hypothesis
          </span>
        </div>

        {keyFindings.length > 0 ? (
          <div className="v2-findings-list">
            {keyFindings.map((f) => (
              <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              当日尚未生成深度 AI 关键发现（或无高重要性新增变化）。上方确定性总体判断与下方统计概览仍可独立审阅；点击“生成 AI 综合研判”可补充多维归因。
            </p>
            {(s.summary?.top_changes || []).length > 0 && (
              <ul style={{ margin: '6px 0 0', paddingLeft: '18px' }}>
                {(s.summary?.top_changes || []).map((c) => (
                  <li key={c.title} className="small">
                    <strong>{c.title}</strong> — {c.summary}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* 3. Reporting Overview */}
      <section className="v2-section" aria-label="Reporting Overview">
        <div className="v2-section-head">
          <h2 className="v2-section-title">3 · Reporting Overview（报道概览与基准对比）</h2>
          <div style={{ display: 'flex', gap: '12px', fontSize: '0.8rem' }}>
            <Link to={`/explorer/countries?from=${encodeURIComponent(returnPath)}`}>国家比较 →</Link>
            <Link to={`/explorer/topics?from=${encodeURIComponent(returnPath)}`}>议题分布 →</Link>
            <Link to={`/explorer/stance?from=${encodeURIComponent(returnPath)}`}>立场核查 →</Link>
          </div>
        </div>

        <KeyMetricsStrip items={metrics} />

        {trendSeries.length > 0 && (
          <div className="v2-finding-card">
            <TrendLineChart
              data={{
                type: 'trend_line',
                title: '近 14 日涉华报道量趋势（Article Count · published_at）',
                series: trendSeries,
                caption:
                  changeAttribution?.summary_lines?.[0] ||
                  '按发布时间（published_at）去重统计；用于对比当日报道量与近期基准。',
              }}
            />
          </div>
        )}

        {g && (
          <div className="v2-finding-card">
            <StanceStackedBar
              data={{
                type: 'stance_stacked',
                title: '当日媒体自身对华立场分布（target = china_mainland）',
                caption:
                  'Unclassified 保留在总文章数中，但不进入正/中/负比例分母；引述对象观点不继承为媒体自身立场。',
                data: {
                  article_count: g.article_count,
                  positive_count: g.positive_count,
                  neutral_count: g.neutral_count,
                  negative_count: g.negative_count,
                  unclassified_count: g.unclassified_count,
                  positive_rate: g.positive_rate,
                  neutral_rate: g.neutral_rate,
                  negative_rate: g.negative_rate,
                  stance_coverage_rate: g.stance_coverage_rate,
                },
              }}
            />
          </div>
        )}

        {changeAttribution && (
          <div className="gni-table-block">
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '8px',
                marginBottom: '8px',
              }}
            >
              <strong style={{ fontSize: '0.9rem' }}>变化归因与议题增量（确定性统计）</strong>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '12px', fontSize: '0.82rem' }}>
                <span>
                  今日 <strong>{changeAttribution.article_count}</strong> 篇
                </span>
                <span
                  style={{
                    color:
                      changeAttribution.delta_vs_yesterday > 0
                        ? '#15803d'
                        : changeAttribution.delta_vs_yesterday < 0
                          ? '#b91c1c'
                          : 'var(--ink-3)',
                    fontWeight: 600,
                  }}
                >
                  较昨日 {changeAttribution.delta_vs_yesterday >= 0 ? '+' : ''}
                  {changeAttribution.delta_vs_yesterday} 篇
                </span>
                <span
                  style={{
                    color:
                      changeAttribution.delta_vs_7d_avg > 0
                        ? '#15803d'
                        : changeAttribution.delta_vs_7d_avg < 0
                          ? '#b91c1c'
                          : 'var(--ink-3)',
                    fontWeight: 600,
                  }}
                >
                  较 7 日均值 {changeAttribution.delta_vs_7d_avg >= 0 ? '+' : ''}
                  {changeAttribution.delta_vs_7d_avg.toFixed(1)} 篇
                </span>
              </div>
            </div>
            {(data.visualizations?.topic_delta?.items?.length ||
              changeAttribution.top_contributing_topics?.length) ? (
              <div className="gni-table-wrap">
                <table className="gni-table">
                  <thead>
                    <tr>
                      <th>议题（多标签允许重叠）</th>
                      <th className="gni-num">今日篇数</th>
                      <th className="gni-num">占当日比例</th>
                      <th className="gni-num">较昨日变化</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(data.visualizations?.topic_delta?.items?.length
                      ? data.visualizations.topic_delta.items.slice(0, 8).map((item) => ({
                          label: item.topic,
                          count: item.article_count,
                          delta: item.delta,
                        }))
                      : (changeAttribution.top_contributing_topics || []).map((t) => ({
                          label: t.label_zh || t.topic_id,
                          count: t.article_count,
                          delta: null as number | null,
                        }))
                    ).map((row) => {
                      const share =
                        changeAttribution.article_count > 0
                          ? `${((row.count / changeAttribution.article_count) * 100).toFixed(1)}%`
                          : '—'
                      const d = row.delta
                      const deltaColor =
                        typeof d === 'number'
                          ? d > 0
                            ? '#15803d'
                            : d < 0
                              ? '#b91c1c'
                              : 'var(--ink-3)'
                          : 'var(--ink-3)'
                      return (
                        <tr key={row.label}>
                          <td>{row.label}</td>
                          <td className="gni-num">{row.count}</td>
                          <td className="gni-num">{share}</td>
                          <td className="gni-num" style={{ color: deltaColor, fontWeight: 600 }}>
                            {typeof d === 'number' ? `${d > 0 ? '+' : ''}${d}` : '—'}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>
        )}

        {countryRows.length > 0 && (
          <StanceMatrixTable
            dimensionLabel="信源所属国家"
            rows={countryRows}
          />
        )}

        {topicRows.length > 0 && (
          <div className="v2-finding-card">
            <div className="v2-finding-header" style={{ justifyContent: 'space-between' }}>
              <strong style={{ fontSize: '0.88rem' }}>当日活跃议题（多标签允许重叠）</strong>
              <span className="muted small">同一文章可命中多个议题，议题数之和不等于全球去重总量</span>
            </div>
            <div className="gni-ev-chips">
              {topicRows.map((t) => (
                <Link
                  key={t.scope_id}
                  to={`/explorer/articles?topic=${encodeURIComponent(t.scope_id)}&from=${encodeURIComponent(returnPath)}`}
                  className="gni-ev-chip"
                >
                  <span>{t.label_zh || t.scope_id}</span>
                  <span className="gni-ev-chip-kind">{t.article_count} 篇</span>
                </Link>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* 4. Major Developments */}
      <section className="v2-section" aria-label="Major Developments">
        <div className="v2-section-head">
          <h2 className="v2-section-title">4 · Major Developments（重点事件进展）</h2>
          <Link to={`/explorer/events?from=${encodeURIComponent(returnPath)}`} className="small">
            查看全部事件 →
          </Link>
        </div>

        <EventHeatCard
          data={(s as unknown as { event_heat?: EventHeatData }).event_heat}
          eventAiMap={eventAiMap}
          title="TOP EVENTS · 近 7 日事件热度"
        />

        {majorEvents.length > 0 ? (
          <div className="v2-event-list">
            {majorEvents.map((ev) => (
              <EventSummaryCard key={ev.event_id} event={ev} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              当日无聚合入主列表的重点事件。
            </p>
          </div>
        )}

        {assessments.event_analysis && (
          <EventInterpretationCards
            assessment={assessments.event_analysis}
            heading="AI 重点事件研判（与上方确定性事件元数据分列）"
          />
        )}
      </section>

      {/* 5. Emerging Signals & Research Relevance */}
      <section className="v2-section" aria-label="Emerging Signals and Research Relevance">
        <div className="v2-section-head">
          <h2 className="v2-section-title">5 · Emerging Signals &amp; Research Relevance（新兴信号与研究关联）</h2>
          <Link to="/alerts" className="small">
            查看全部信号与预警 →
          </Link>
        </div>

        <div className="v2-finding-card">
          <div className="v2-finding-header">
            <span className="v2-badge v2-badge-fact">Observed Facts</span>
            <strong style={{ fontSize: '0.88rem' }}>确定性监测异动与信号（{anomalies.length}）</strong>
          </div>
          {anomalies.length > 0 ? (
            <ul style={{ margin: '4px 0 0', paddingLeft: '18px' }} className="small">
              {anomalies.slice(0, 6).map((a, idx) => {
                const rec = a as AnomalyRecord
                const { headline, detail, original } = describeAnomaly(rec, eventAiMap)
                return (
                  <li key={String(rec.id || rec.event_id || rec.article_id || idx)} style={{ marginBottom: '6px' }}>
                    <strong>{headline}</strong>
                    {detail ? <span> — {detail}</span> : null}
                    {original ? (
                      <div className="muted" style={{ fontSize: '0.78rem' }}>
                        原文：{original}
                      </div>
                    ) : null}
                  </li>
                )
              })}
            </ul>
          ) : (
            <p className="muted small" style={{ margin: 0 }}>
              当日未触发确定性统计异动或高严重度情报信号。
            </p>
          )}
        </div>

        <div className="v2-finding-card">
          <div className="v2-finding-header">
            <span className="v2-badge v2-badge-hypothesis">Research Relevance / Hypothesis</span>
            <strong style={{ fontSize: '0.88rem' }}>分析推断与潜在研究关联</strong>
          </div>
          <p className="muted small" style={{ margin: 0 }}>
            以下内容属于潜在研究关联与条件性假设，不代表已证实的经济损失、企业利润变化或股价方向。
          </p>
          {riskFindings.length > 0 ? (
            <div className="v2-findings-list" style={{ marginTop: '6px' }}>
              {riskFindings.map((f) => (
                <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
              ))}
            </div>
          ) : riskAssessment?.executive_summary ? (
            <p className="small" style={{ margin: '6px 0 0' }}>
              {riskAssessment.executive_summary}
            </p>
          ) : (
            <p className="muted small" style={{ margin: '4px 0 0' }}>
              尚未运行风险信号或叙事研判任务。
            </p>
          )}
        </div>
      </section>

      {/* 6. Watchlist */}
      <section id="watchlist" className="v2-section" aria-label="Watchlist">
        <div className="v2-section-head">
          <h2 className="v2-section-title">6 · Watchlist（下一步观察事项）</h2>
          <span className="v2-section-sub">附触发条件与证伪条件</span>
        </div>

        {watchlist.length > 0 ? (
          <div className="v2-findings-list">
            {watchlist.map((w, idx) => {
              const badge = timeCertaintyMeta(w.time_certainty)
              const domains = w.research_relevance?.domains || []
              return (
                <div key={w.id || idx} className="v2-finding-card">
                  <div className="v2-finding-header">
                    <span className={`v2-badge ${badge.cls}`}>{badge.text}</span>
                    {w.expected_time && <span className="v2-badge">{w.expected_time}</span>}
                    <strong>{w.observation_object || w.signal || '观察项'}</strong>
                  </div>
                  {w.signal && w.signal !== w.observation_object && (
                    <div className="small">{w.signal}</div>
                  )}
                  <dl className="v2-finding-dl">
                    {w.potential_trigger && (
                      <>
                        <dt>支持/触发条件</dt>
                        <dd>{w.potential_trigger}</dd>
                      </>
                    )}
                    {w.invalidation_condition && (
                      <>
                        <dt>证伪条件</dt>
                        <dd>{w.invalidation_condition}</dd>
                      </>
                    )}
                    {w.alternative_scenario && (
                      <>
                        <dt>替代解释</dt>
                        <dd>{w.alternative_scenario}</dd>
                      </>
                    )}
                  </dl>
                  {domains.length > 0 && (
                    <div className="gni-rr-domains">
                      {domains.map((d) => (
                        <span key={d} className="gni-domain-pill">
                          {formatDomainLabel(d)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              当日无新增专项观察事项，继续按常规监测窗口跟踪。
            </p>
          </div>
        )}
      </section>

      {/* 7. Methodology & Limitations */}
      <section className="v2-section" aria-label="Methodology and Limitations">
        <ReportMethodologyAccordion
          methodologyVersion={data.methodology_version}
          taxonomyVersion={data.taxonomy_version}
          disclaimer={data.disclaimer}
          limitations={data.report_package?.limitations || []}
          qualityNotes={s.quality?.notes || []}
          extraDetails={[
            { label: '分析积压', value: String(s.quality?.missing_analysis ?? 0) },
            { label: '采集异常源', value: String(s.overview_stats?.crawl_summary?.failing ?? 0) },
            {
              label: '当日无样本国家',
              value: (s.quality?.countries_without_sample || []).join('、') || '无',
            },
          ]}
        />
      </section>
    </>
  )
}
