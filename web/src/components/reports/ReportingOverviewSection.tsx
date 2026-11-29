import { Link } from 'react-router-dom'
import type { V1StatRow } from '../../api'
import { StanceMatrixTable } from '../tables/StanceMatrixTable'
import { KeyMetricsStrip } from './KeyMetricsStrip'
import type { MetricItemVM } from './reportAdapter'
import { SharePieChart } from './SharePieChart'
import { StanceStackedBar, TrendLineChart } from './ReportVisualizations'

export type ReportingOverviewProps = {
  sectionNumber: number
  /** 报告周期标签，用于标题文案：当日 / 本周 / 本月 */
  periodLabel: string
  returnPath: string
  metrics: MetricItemVM[]
  trend?: {
    title: string
    series: Array<{ label: string; article_count: number; is_partial?: boolean }>
    caption?: string
  }
  /** 全局统计行（GLOBAL），用于媒体立场分布条 */
  global?: V1StatRow | null
  countries: V1StatRow[]
  boards: V1StatRow[]
  topics: V1StatRow[]
  /** 上一周期同口径统计，用于立场矩阵的上期 / 量变列 */
  prev?: {
    countries?: V1StatRow[]
    boards?: V1StatRow[]
    topics?: V1StatRow[]
  }
}

export function ReportingOverviewSection({
  sectionNumber,
  periodLabel,
  returnPath,
  metrics,
  trend,
  global: g,
  countries,
  boards,
  topics,
  prev,
}: ReportingOverviewProps) {
  const countryRows = countries.filter((r) => r.article_count > 0)
  const boardRows = boards.filter((r) => r.article_count > 0)
  const allTopicRows = topics.filter((r) => r.article_count > 0)

  return (
    <section className="v2-section" aria-label="Reporting Overview">
      <div className="v2-section-head">
        <h2 className="v2-section-title">{sectionNumber} · Reporting Overview（报道概览与基准对比）</h2>
        <div style={{ display: 'flex', gap: '12px', fontSize: '0.8rem' }}>
          <Link to={`/explorer/countries?from=${encodeURIComponent(returnPath)}`}>国家比较 →</Link>
          <Link to={`/explorer/topics?from=${encodeURIComponent(returnPath)}`}>议题分布 →</Link>
          <Link to={`/explorer/stance?from=${encodeURIComponent(returnPath)}`}>立场核查 →</Link>
        </div>
      </div>

      <KeyMetricsStrip items={metrics} />

      {trend && trend.series.length > 0 && (
        <div className="v2-finding-card">
          <TrendLineChart
            data={{
              type: 'trend_line',
              title: trend.title,
              series: trend.series,
              caption: trend.caption,
            }}
          />
        </div>
      )}

      {g && (
        <div className="v2-finding-card">
          <StanceStackedBar
            data={{
              type: 'stance_stacked',
              title: `${periodLabel}媒体自身对华立场分布（target = china_mainland）`,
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

      {(countryRows.length > 0 || boardRows.length > 0 || allTopicRows.length > 0) && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
            gap: '12px',
          }}
        >
          <SharePieChart
            title="信源所属国家报道占比"
            items={countryRows.map((r) => ({
              label: r.label_zh || r.scope_id,
              value: r.article_count,
            }))}
            maxSlices={6}
          />
          <SharePieChart
            title="四大板块报道占比"
            items={boardRows.map((r) => ({
              label: r.label_zh || r.scope_id,
              value: r.article_count,
            }))}
            maxSlices={4}
          />
          <SharePieChart
            title="15 个议题报道占比"
            items={allTopicRows.map((r) => ({
              label: r.label_zh || r.scope_id,
              value: r.article_count,
            }))}
            maxSlices={6}
          />
        </div>
      )}

      {countryRows.length > 0 && (
        <StanceMatrixTable
          dimensionLabel="信源所属国家"
          rows={countryRows}
          prevRows={prev?.countries}
        />
      )}

      {boardRows.length > 0 && (
        <StanceMatrixTable
          dimensionLabel="四大板块（板块间允许重叠）"
          rows={boardRows}
          prevRows={prev?.boards}
        />
      )}

      {allTopicRows.length > 0 && (
        <StanceMatrixTable
          dimensionLabel="15 个议题（允许跨议题重叠）"
          rows={allTopicRows}
          prevRows={prev?.topics}
        />
      )}
    </section>
  )
}
