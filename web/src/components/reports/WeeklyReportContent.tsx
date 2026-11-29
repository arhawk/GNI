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

export function WeeklyReportContent({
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
  const returnPath = `/research?tab=weekly`

  const metrics = useMemo(() => adaptPeriodMetrics(data, 'weekly'), [data])

  const changeFindings = useMemo(() => {
    if ((assessments.change_detection_assessment?.key_findings || []).length > 0) {
      return collectDeduplicatedFindings(undefined, assessments, ['change_detection_assessment'], 4)
    }
    return collectDeduplicatedFindings(undefined, assessments, ['overall_situation_assessment'], 4)
  }, [assessments])

  const implicationFindings = useMemo(
    () =>
      collectDeduplicatedFindings(
        undefined,
        assessments,
        ['risk_signal_assessment', 'narrative_analysis'],
        4,
      ),
    [assessments],
  )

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
        analysis_stage: typeof ev.analysis_stage === 'string' ? ev.analysis_stage : null,
        overview_text: typeof ev.overview_text === 'string' ? ev.overview_text : null,
        article_count: Number(ev.this_week_articles ?? ev.article_count ?? 0),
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

  const eventEvolution = Array.isArray(sections.event_evolution)
    ? (sections.event_evolution as Array<Record<string, unknown>>)
    : []
  const topicShareChange = Array.isArray(sections.topic_share_change)
    ? (sections.topic_share_change as Array<Record<string, unknown>>)
    : []
  const countryRows = ((v1.countries || []) as V1StatRow[]).filter((c) => c.article_count > 0)
  const srcConc = (sections.source_concentration || {}) as Record<string, unknown>
  const newCountries = Array.isArray(sections.new_countries)
    ? (sections.new_countries as string[])
    : []

  return (
    <>
      {/* 1. Executive Summary */}
      <ExecutiveJudgmentPanel
        judgment={primaryJudgment}
        classification={assessments.overall_situation_assessment ? 'Interpretation' : 'Observation'}
        evidenceScopeNote={`周报窗口：${data.period} · 文章级重算去重总量 ${g?.article_count ?? data.article_count ?? 0} 篇 · 立场覆盖率 ${formatPctValue(g?.stance_coverage_rate)}（不通过简单平均日报得出）。`}
        assessments={assessments}
        assessmentsMeta={data.assessments_meta}
        analyzing={analyzing}
        analyzeError={analyzeError}
        onGenerate={onGenerate}
        onRetryFailed={onRetryFailed}
      />

      <KeyMetricsStrip items={metrics} />

      {/* 2. Weekly Changes */}
      <section className="v2-section" aria-label="Weekly Changes">
        <div className="v2-section-head">
          <h2 className="v2-section-title">2 · Weekly Changes（本周变化与核心发现）</h2>
          <span className="v2-section-sub">本周 vs 上周等长窗口对比</span>
        </div>

        {data.visualizations?.trend_line && (
          <div className="v2-finding-card">
            <TrendLineChart data={data.visualizations.trend_line} />
          </div>
        )}

        {changeFindings.length > 0 ? (
          <div className="v2-findings-list">
            {changeFindings.map((f) => (
              <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              尚未生成周度变化归因 AI 研判；点击上方“生成 AI 综合研判”补充周度归因解释。
            </p>
          </div>
        )}
      </section>

      {/* 3. Major Event Evolution */}
      <section className="v2-section" aria-label="Major Event Evolution">
        <div className="v2-section-head">
          <h2 className="v2-section-title">3 · Major Event Evolution（重点事件演进）</h2>
          <Link to={`/explorer/events?from=${encodeURIComponent(returnPath)}`} className="small">
            浏览全部事件 →
          </Link>
        </div>

        <EventHeatCard
          data={(sections as { event_heat?: EventHeatData }).event_heat}
          eventAiMap={eventAiMap}
          title="TOP EVENTS · 近 14 日事件热度"
        />

        {eventEvolution.length > 0 && (
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>事件</th>
                  <th>演化阶段</th>
                  <th className="gni-num">本周篇数</th>
                  <th className="gni-num">上周篇数</th>
                  <th className="gni-num">新增国家</th>
                </tr>
              </thead>
              <tbody>
                {eventEvolution.slice(0, 10).map((ev, idx) => (
                  <tr key={String(ev.event_id || idx)}>
                    <td>
                      {ev.event_id ? (
                        <Link to={`/events/${String(ev.event_id)}`}>{String(ev.title || ev.event_id)}</Link>
                      ) : (
                        String(ev.title || '—')
                      )}
                    </td>
                    <td>
                      <span className="v2-badge v2-badge-inference">{String(ev.analysis_stage || 'Unknown')}</span>
                    </td>
                    <td className="gni-num">{Number(ev.this_week_articles ?? 0)}</td>
                    <td className="gni-num">{Number(ev.prev_week_articles ?? 0)}</td>
                    <td className="gni-num">{Number(ev.new_country_count ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {majorEvents.length > 0 && (
          <div className="v2-event-list">
            {majorEvents.map((ev) => (
              <EventSummaryCard key={ev.event_id} event={ev} returnContextPath={returnPath} />
            ))}
          </div>
        )}

        {assessments.event_analysis && (
          <EventInterpretationCards
            assessment={assessments.event_analysis}
            heading="AI 事件演进研判"
          />
        )}
      </section>

      {/* 4. Country & Media Framing */}
      <section className="v2-section" aria-label="Country and Media Framing">
        <div className="v2-section-head">
          <h2 className="v2-section-title">4 · Country &amp; Media Framing（跨国媒体框架比较）</h2>
          <Link to={`/explorer/countries?from=${encodeURIComponent(returnPath)}`} className="small">
            进入国家比较视图 →
          </Link>
        </div>
        {countryRows.length > 0 && (
          <StanceMatrixTable dimensionLabel="信源所属国家" rows={countryRows} />
        )}
        {assessments.country_comparison && (
          <CrossCountryAnalysisBlock assessment={assessments.country_comparison} />
        )}
      </section>

      {/* 5. Topic and Narrative Dynamics */}
      <section className="v2-section" aria-label="Topic and Narrative Dynamics">
        <div className="v2-section-head">
          <h2 className="v2-section-title">5 · Topic and Narrative Dynamics（议题与叙事动态）</h2>
          <div style={{ display: 'flex', gap: '12px', fontSize: '0.8rem' }}>
            <Link to={`/explorer/topics?from=${encodeURIComponent(returnPath)}`}>议题分析 →</Link>
            <Link to={`/explorer/narratives?from=${encodeURIComponent(returnPath)}`}>叙事分析 →</Link>
          </div>
        </div>

        {topicShareChange.length > 0 && (
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>议题（多标签允许重叠）</th>
                  <th className="gni-num">本周占比</th>
                  <th className="gni-num">上周占比</th>
                  <th className="gni-num">变化 (pp)</th>
                </tr>
              </thead>
              <tbody>
                {topicShareChange.slice(0, 8).map((row, idx) => {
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

      {/* 6. Sentiment & Stance */}
      <section className="v2-section" aria-label="Sentiment and Stance">
        <div className="v2-section-head">
          <h2 className="v2-section-title">6 · Sentiment &amp; Stance（情感与对华立场）</h2>
          <Link to={`/explorer/stance?from=${encodeURIComponent(returnPath)}`} className="small">
            进入立场核查视图 →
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

      {/* 7. Research Implications */}
      <section className="v2-section" aria-label="Research Implications">
        <div className="v2-section-head">
          <h2 className="v2-section-title">7 · Research Implications（研究含义与条件性判断）</h2>
          <span className="v2-section-sub">明确区分观察与潜在研究关联</span>
        </div>
        {implicationFindings.length > 0 ? (
          <div className="v2-findings-list">
            {implicationFindings.map((f) => (
              <ResearchFindingCard key={f.id} finding={f} returnContextPath={returnPath} />
            ))}
          </div>
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              暂无已生成的风险信号或叙事研究含义。
            </p>
          </div>
        )}
      </section>

      {/* 8. Next Week Watchlist */}
      <section id="watchlist" className="v2-section" aria-label="Next Week Watchlist">
        <div className="v2-section-head">
          <h2 className="v2-section-title">8 · Next Week Watchlist（下周重点观察清单）</h2>
          <Link to="/alerts" className="small">
            查看信号与预警 →
          </Link>
        </div>
        {assessments.outlook_assessment ? (
          <OutlookSignalsPanel assessment={assessments.outlook_assessment} />
        ) : (
          <div className="v2-finding-card">
            <p className="muted small" style={{ margin: 0 }}>
              尚未生成下周展望观察清单。
            </p>
          </div>
        )}
      </section>

      {/* 9. Methodology & Limitations */}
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
            { label: '本周新进入国家', value: newCountries.join('、') || '无' },
          ]}
        />
      </section>
    </>
  )
}
