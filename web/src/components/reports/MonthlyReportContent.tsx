import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import type { PeriodReport, V1StatRow, V1StatsByScope } from '../../api'
import {
  CrossCountryAnalysisBlock,
  EventInterpretationCards,
  OutlookSignalsPanel,
  StanceAnalysisBlock,
  TopicTrendAnalysisBlock,
} from '../narrative'
import { StanceMatrixTable } from '../tables/StanceMatrixTable'
import { EventHeatCard, type EventHeatData } from './EventHeatCard'
import { EventSummaryCard, type EventSummaryItem } from './EventSummaryCard'
import { ExecutiveJudgmentPanel } from './ExecutiveJudgmentPanel'
import { KeyMetricsStrip } from './KeyMetricsStrip'
import {
  adaptPeriodMetrics,
  collectDeduplicatedFindings,
  extractEventAnglesByEventId,
  formatPctValue,
} from './reportAdapter'
import { ReportMethodologyAccordion } from './ReportMethodologyAccordion'
import { ResearchFindingCard } from './ResearchFindingCard'
import { StanceStackedBar, TrendLineChart } from './ReportVisualizations'

export function MonthlyReportContent({
  data,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  data: PeriodReport
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
}) {
  const sections = (data.sections || {}) as Record<string, unknown>
  const assessments = useMemo(() => data.assessments || {}, [data.assessments])
  const v1 = (sections.v1_stats || {}) as V1StatsByScope
  const g = v1.global
  const returnPath = `/research?tab=monthly`

  const metrics = useMemo(() => adaptPeriodMetrics(data, 'monthly'), [data])

  const narrativeFindings = useMemo(
    () => collectDeduplicatedFindings(undefined, assessments, ['narrative_analysis'], 5),
    [assessments],
  )
  const strategicFindings = useMemo(() => {
    if ((assessments.overall_situation_assessment?.key_findings || []).length > 0) {
      return collectDeduplicatedFindings(undefined, assessments, ['overall_situation_assessment'], 5)
    }
    return collectDeduplicatedFindings(undefined, assessments, ['risk_signal_assessment'], 5)
  }, [assessments])

  const summaryObj = (sections.summary || {}) as Record<string, unknown>
  const primaryJudgment =
    assessments.overall_situation_assessment?.executive_summary ||
    String(summaryObj.overview_text || summaryObj.judgment_text || '')

  const eventAiMap = useMemo(() => extractEventAnglesByEventId(assessments), [assessments])

  const majorEvents: EventSummaryItem[] = useMemo(() => {
    const raw = Array.isArray(sections.major_events)
      ? (sections.major_events as Array<Record<string, unknown>>)
      : []
    return raw.slice(0, 8).map((ev) => {
      const eid = String(ev.event_id || ev.id || '')
      const cov = (ev.coverage || {}) as Record<string, unknown>
      const covCountries = Array.isArray(cov.countries)
        ? cov.countries.map(String)
        : Array.isArray(ev.countries)
          ? ev.countries.map(String)
          : []
      return {
        event_id: eid,
        title: String(ev.title || ev.canonical_title || '未命名事件'),
        event_time: typeof ev.event_time === 'string' ? ev.event_time : null,
        event_time_basis: typeof ev.event_time_basis === 'string' ? ev.event_time_basis : null,
        overview_text: typeof ev.overview_text === 'string' ? ev.overview_text : null,
        article_count: Number(ev.this_month_articles ?? ev.month_articles ?? ev.article_count ?? 0),
        country_count: covCountries.length || Number(ev.country_count ?? 0),
        countries: covCountries,
        by_country_views: Array.isArray(ev.by_country_views)
          ? (ev.by_country_views as EventSummaryItem['by_country_views'])
          : undefined,
        ai_interpretation: eventAiMap[eid],
        evidence: Array.isArray(ev.evidence) ? (ev.evidence as EventSummaryItem['evidence']) : [],
      }
    })
  }, [sections.major_events, eventAiMap])

  const topicShareChange = Array.isArray(sections.topic_share_change)
    ? (sections.topic_share_change as Array<Record<string, unknown>>)
    : []
  const countryRows = ((v1.countries || []) as V1StatRow[]).filter((c) => c.article_count > 0)
  const srcConc = (sections.source_concentration || {}) as Record<string, unknown>
  const newCountries = Array.isArray(sections.new_countries)
    ? (sections.new_countries as string[])
    : []
  const judgmentReview = (sections.judgment_review || {}) as Record<string, unknown>
  const verifiedRows = Array.isArray(judgmentReview.verified_in_period)
    ? (judgmentReview.verified_in_period as Array<Record<string, unknown>>)
    : []

  return (
    <>
      {/* 1. Executive Strategic Assessment */}
      <ExecutiveJudgmentPanel
        judgment={primaryJudgment}
        classification={assessments.overall_situation_assessment ? 'Interpretation' : 'Observation'}
        evidenceScopeNote={`月报窗口：${data.period}（${data.window_spec?.window_mode === 'rolling_30d' ? '自定义滚动 30 天' : '自然月'}）· 文章级重算去重总量 ${g?.article_count ?? data.article_count ?? 0} 篇 · 立场覆盖率 ${formatPctValue(g?.stance_coverage_rate)}。`}
        assessments={assessments}
        assessmentsMeta={data.assessments_meta}
        analyzing={analyzing}
        analyzeError={analyzeError}
        onGenerate={onGenerate}
        onRetryFailed={onRetryFailed}
      />

      {/* 2. Monthly Overview */}
      <section className="v2-section" aria-label="Monthly Overview">
        <div className="v2-section-head">
          <h2 className="v2-section-title">2 · Monthly Overview（月度概览与长期基线）</h2>
          <Link to={`/explorer/trends?from=${encodeURIComponent(returnPath)}`} className="small">
            历史趋势分析 →
          </Link>
        </div>

        <KeyMetricsStrip items={metrics} />

        {data.visualizations?.trend_line && (
          <div className="v2-finding-card">
            <TrendLineChart data={data.visualizations.trend_line} />
          </div>
        )}

        {verifiedRows.length > 0 && (
          <div className="v2-finding-card">
            <strong style={{ fontSize: '0.88rem' }}>历史研判验证与修正（Judgment Review）</strong>
            <div className="gni-table-wrap" style={{ marginTop: '6px' }}>
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>上期判断</th>
                    <th>验证结果</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {verifiedRows.slice(0, 6).map((r, idx) => (
                    <tr key={idx}>
                      <td>{String(r.claim || '—')}</td>
                      <td>
                        <span className="v2-badge">{String(r.status || 'pending')}</span>
                      </td>
                      <td className="muted small">{String(r.error_reason || r.evidence_note || '—')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* 3. Structural Topic Dynamics */}
      <section className="v2-section" aria-label="Structural Topic Dynamics">
        <div className="v2-section-head">
          <h2 className="v2-section-title">3 · Structural Topic Dynamics（结构性议题动态）</h2>
          <Link to={`/explorer/topics?from=${encodeURIComponent(returnPath)}`} className="small">
            进入议题分析 →
          </Link>
        </div>

        {topicShareChange.length > 0 && (
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>议题（多标签允许重叠）</th>
                  <th className="gni-num">本期占比</th>
                  <th className="gni-num">上期占比</th>
                  <th className="gni-num">变化 (pp)</th>
                </tr>
              </thead>
              <tbody>
                {topicShareChange.slice(0, 10).map((row, idx) => {
                  const delta = Number(row.delta_pp ?? 0)
                  return (
                    <tr key={String(row.topic || idx)}>
                      <td>{String(row.topic || '—')}</td>
                      <td className="gni-num">{Number(row.share_this_pct ?? 0).toFixed(1)}%</td>
                      <td className="gni-num">{Number(row.share_last_pct ?? 0).toFixed(1)}%</td>
                      <td className={`gni-num ${delta > 0 ? 'gni-c-pos' : delta < 0 ? 'gni-c-neg' : ''}`}>
                        {delta > 0 ? `+${delta.toFixed(1)}` : delta.toFixed(1)}pp
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {assessments.topic_analysis && (
          <TopicTrendAnalysisBlock assessment={assessments.topic_analysis} />
        )}
      </section>

      {/* 4. Country & Media Landscape */}
      <section className="v2-section" aria-label="Country and Media Landscape">
        <div className="v2-section-head">
          <h2 className="v2-section-title">4 · Country &amp; Media Landscape（国别与媒体格局）</h2>
          <Link to={`/explorer/countries?from=${encodeURIComponent(returnPath)}`} className="small">
            进入国家比较 →
          </Link>
        </div>
        {countryRows.length > 0 && (
          <StanceMatrixTable dimensionLabel="信源所属国家" rows={countryRows} />
        )}
        {assessments.country_comparison && (
          <CrossCountryAnalysisBlock assessment={assessments.country_comparison} />
        )}
      </section>

      {/* 5. Major Events Review */}
      <section className="v2-section" aria-label="Major Events Review">
        <div className="v2-section-head">
          <h2 className="v2-section-title">5 · Major Events Review（月度重大事件回顾）</h2>
          <Link to={`/explorer/events?from=${encodeURIComponent(returnPath)}`} className="small">
            查看全部事件 →
          </Link>
        </div>
        <EventHeatCard
          data={(sections as { event_heat?: EventHeatData }).event_heat}
          eventAiMap={eventAiMap}
          title="TOP EVENTS · 近 30 日事件热度"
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
              本期无重点回顾事件。
            </p>
          </div>
        )}
        {assessments.event_analysis && (
          <EventInterpretationCards
            assessment={assessments.event_analysis}
            heading="AI 重大事件复盘"
          />
        )}
      </section>

      {/* 6. Narrative Evolution */}
      <section className="v2-section" aria-label="Narrative Evolution">
        <div className="v2-section-head">
          <h2 className="v2-section-title">6 · Narrative Evolution（叙事演变）</h2>
          <Link to={`/explorer/narratives?from=${encodeURIComponent(returnPath)}`} className="small">
            进入叙事聚类视图 →
          </Link>
        </div>
        {narrativeFindings.length > 0 ? (
          <div className="v2-findings-list">
            {narrativeFindings.map((f) => (
              <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              尚未生成月度叙事演变研判。
            </p>
          </div>
        )}
      </section>

      {/* 7. Sentiment & Stance Dynamics */}
      <section className="v2-section" aria-label="Sentiment and Stance Dynamics">
        <div className="v2-section-head">
          <h2 className="v2-section-title">7 · Sentiment &amp; Stance Dynamics（情感与对华立场长期动态）</h2>
          <Link to={`/explorer/stance?from=${encodeURIComponent(returnPath)}`} className="small">
            进入立场核查 →
          </Link>
        </div>
        {data.visualizations?.stance_stacked && (
          <div className="v2-finding-card">
            <StanceStackedBar data={data.visualizations.stance_stacked} />
          </div>
        )}
        {assessments.sentiment_stance_analysis && (
          <StanceAnalysisBlock assessment={assessments.sentiment_stance_analysis} />
        )}
      </section>

      {/* 8. Strategic Research Implications */}
      <section className="v2-section" aria-label="Strategic Research Implications">
        <div className="v2-section-head">
          <h2 className="v2-section-title">8 · Strategic Research Implications（战略研究含义）</h2>
          <span className="v2-section-sub">区分结构性观察与条件性假设</span>
        </div>
        {strategicFindings.length > 0 ? (
          <div className="v2-findings-list">
            {strategicFindings.map((f) => (
              <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              尚未生成月度战略研究含义。
            </p>
          </div>
        )}
      </section>

      {/* 9. Next Month Watchlist */}
      <section id="watchlist" className="v2-section" aria-label="Next Month Watchlist">
        <div className="v2-section-head">
          <h2 className="v2-section-title">9 · Next Month Watchlist（下月重点观察清单）</h2>
          <Link to="/alerts" className="small">
            查看信号与预警 →
          </Link>
        </div>
        {assessments.outlook_assessment ? (
          <OutlookSignalsPanel assessment={assessments.outlook_assessment} />
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              尚未生成下月展望观察清单。
            </p>
          </div>
        )}
      </section>

      {/* 10. Methodology & Limitations */}
      <section className="v2-section" aria-label="Methodology and Limitations">
        <ReportMethodologyAccordion
          methodologyVersion={data.methodology_version}
          taxonomyVersion={data.taxonomy_version}
          disclaimer={data.disclaimer}
          limitations={data.report_package?.limitations || []}
          extraDetails={[
            {
              label: '信源集中度',
              value:
                srcConc.top1_share_pct != null
                  ? `Top1 ${srcConc.top1_share_pct}% · Top3 ${srcConc.top3_share_pct ?? '—'}%`
                  : '—',
            },
            { label: '本月新进入国家', value: newCountries.join('、') || '无' },
          ]}
        />
      </section>
    </>
  )
}
