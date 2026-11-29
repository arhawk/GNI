import { Link } from 'react-router-dom'
import type { EvidenceRef, V1StatRow } from '../../api'
import type { DashboardPayload, ExecutiveJudgmentItem, KeyWatchlistItem } from '../../apiV2'
import { EvidenceChips } from '../narrative/EvidenceChips'
import { ClassificationBadge, formatDomainLabel } from '../narrative/IntelligenceHeader'
import { fmtPct, SectionCard, StanceBar } from '../StateBlocks'
import '../intel.css'
import '../narrative/narrative.css'

function timeCertaintyBadge(tc?: string): { text: string; cls: string } {
  switch ((tc || '').toLowerCase()) {
    case 'confirmed_date':
      return { text: '已确定时间', cls: 'gni-cls-fact' }
    case 'expected_window':
      return { text: '预计时间', cls: 'gni-cls-forecast' }
    default:
      return { text: '尚无明确时间', cls: 'gni-cls-hypothesis' }
  }
}

export function ExecutiveOverview({
  overview,
  judgments = [],
  watchlist = [],
  hasAssessments = false,
  loading = false,
  failed = false,
}: {
  overview?: DashboardPayload['executive_overview'] | null
  judgments?: ExecutiveJudgmentItem[]
  watchlist?: KeyWatchlistItem[]
  hasAssessments?: boolean
  loading?: boolean
  failed?: boolean
}) {
  if (!overview) {
    if (loading) {
      return (
        <section className="intel-page" style={{ marginBottom: '1.1rem' }} aria-label="Executive Overview">
          <SectionCard
            title="Executive Overview"
            subtitle="正在加载核心指标快照…"
          >
            <p className="muted small" style={{ margin: 0 }}>
              指标加载中，下方日报正文可正常阅读。
            </p>
          </SectionCard>
        </section>
      )
    }
    if (failed) {
      return (
        <section className="intel-page" style={{ marginBottom: '1.1rem' }} aria-label="Executive Overview">
          <SectionCard
            title="Executive Overview"
            subtitle="指标接口暂不可用，不影响下方日报阅读"
          >
            <p className="muted small" style={{ margin: 0 }}>
              未能获取核心 KPI 快照（/api/dashboard 请求失败），请参考下方各章节完整统计。
            </p>
          </SectionCard>
        </section>
      )
    }
    return null
  }

  const st = overview.stance_distribution
  const classifiedCount = st?.classified_count ?? 0
  const unclassifiedCount = st?.unclassified_count ?? 0
  const vsYesterdayDelta = overview.vs_yesterday?.delta
  const vs7dDelta = overview.vs_7d_avg?.delta

  return (
    <section className="intel-page" style={{ marginBottom: '1.1rem' }} aria-label="Executive Overview">
      <SectionCard
        title="Executive Overview · 每日执行摘要"
        subtitle="基于确定性 V1.0 统计快照（Unique Article Count，严格按 published_at 与信源国家归属）"
      >
        <div className="intel-kpi-row">
          <div className="intel-kpi-card primary">
            <div className="intel-kpi-label">今日涉华唯一文章总量 (Article Count)</div>
            <div className="intel-kpi-value">{overview.article_count ?? '—'}</div>
            <div className="intel-kpi-sub">
              较昨日{' '}
              {typeof vsYesterdayDelta === 'number'
                ? `${vsYesterdayDelta >= 0 ? '+' : ''}${vsYesterdayDelta}`
                : '—'}{' '}
              · 较7日均{' '}
              {typeof vs7dDelta === 'number'
                ? `${vs7dDelta >= 0 ? '+' : ''}${vs7dDelta}`
                : '—'}
            </div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">高重要事件数</div>
            <div className="intel-kpi-value">{overview.major_events ?? 0}</div>
            <div className="intel-kpi-sub">
              重要度 ≥ 0.7 · 新发现 {overview.new_events ?? 0} 个
            </div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">报道媒体 / 活跃信源</div>
            <div className="intel-kpi-value">
              {overview.reporting_sources ?? '—'}
              <span className="muted small"> / {overview.active_sources ?? '—'}</span>
            </div>
            <div className="intel-kpi-sub">当期涉华发稿信源</div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">Stance Coverage Rate</div>
            <div className="intel-kpi-value">{fmtPct(overview.stance_coverage_rate)}</div>
            <div className="intel-kpi-sub">
              已分类 {classifiedCount} · Unclassified {unclassifiedCount}
            </div>
          </div>
        </div>

        {(judgments.length > 0 || hasAssessments) && (
          <div style={{ marginTop: '0.9rem' }}>
            <div className="intel-header-row" style={{ marginBottom: '0.4rem' }}>
              <strong style={{ fontSize: '0.9rem' }}>
                Executive Judgments · 核心研究判断（{judgments.length}）
              </strong>
              <span className="muted small">按重要性精选，当日无显著变化不凑数</span>
            </div>
            {judgments.length > 0 ? (
              <div className="gni-findings-grid" style={{ margin: 0 }}>
                {judgments.slice(0, 5).map((j, idx) => {
                  const domains = j.research_relevance?.domains || []
                  const refs = (j.evidence_refs || [])
                    .filter((r) => r && (r.ref_id || r.article_id))
                    .map(
                      (r): EvidenceRef => ({
                        type: String(r.type || 'article'),
                        ref_id: String(r.ref_id || r.article_id || ''),
                        label: String(r.label || r.ref_id || r.article_id || ''),
                        url: null,
                      }),
                    )
                  return (
                    <div key={j.finding_id || `${j.title}-${idx}`} className="gni-finding-card">
                      <div className="gni-finding-top">
                        <ClassificationBadge value={j.information_type || j.classification || 'interpretation'} />
                        {j.importance === 'high' && <span className="gni-pill gni-pill-neg">高重要</span>}
                        {j.confidence && <span className="gni-tag">置信度: {j.confidence}</span>}
                      </div>
                      <strong>{j.title}</strong>
                      <div className="small">{j.key_fact || j.conclusion}</div>
                      {j.change_direction && (
                        <div className="muted small">变化比较：{j.change_direction}</div>
                      )}
                      {domains.length > 0 && (
                        <div className="gni-rr-domains">
                          {domains.map((d) => (
                            <span key={d} className="gni-domain-pill">
                              {formatDomainLabel(d)}
                            </span>
                          ))}
                        </div>
                      )}
                      {refs.length > 0 && (
                        <EvidenceChips refs={refs} drawerContext={{ title: j.title }} />
                      )}
                    </div>
                  )
                })}
              </div>
            ) : (
              <p className="muted small" style={{ margin: 0 }}>
                当日无明显高重要性新增变化，保持常规监测观察。
              </p>
            )}
          </div>
        )}

        {watchlist.length > 0 && (
          <div style={{ marginTop: '0.9rem' }}>
            <div className="intel-header-row" style={{ marginBottom: '0.4rem' }}>
              <strong style={{ fontSize: '0.9rem' }}>
                Key Watchlist · 次日重点观察清单（{watchlist.length}）
              </strong>
              <Link to="/outlook" className="muted small">
                查看完整展望与观察清单 →
              </Link>
            </div>
            <ul className="event-list" style={{ margin: 0 }}>
              {watchlist.slice(0, 5).map((w, idx) => {
                const badge = timeCertaintyBadge(w.time_certainty)
                return (
                  <li key={w.id || `${w.observation_object}-${idx}`} style={{ marginBottom: '0.35rem' }}>
                    <div className="gni-finding-top" style={{ marginBottom: '0.15rem' }}>
                      <span className={`gni-cls-badge ${badge.cls}`}>{badge.text}</span>
                      {w.expected_time && <span className="gni-tag">{w.expected_time}</span>}
                      <strong>{w.observation_object || w.signal || '观察项'}</strong>
                    </div>
                    {w.signal && w.signal !== w.observation_object && (
                      <div className="small">{w.signal}</div>
                    )}
                    {w.potential_trigger && (
                      <div className="muted small">验证/触发条件：{w.potential_trigger}</div>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        )}
      </SectionCard>
    </section>
  )
}

export function PeriodExecutiveOverview({
  cadence,
  v1Global,
  kpis,
}: {
  cadence: 'weekly' | 'monthly'
  v1Global: V1StatRow | null | undefined
  kpis: Record<string, number>
}) {
  const isMonthly = cadence === 'monthly'
  const articleCount = v1Global?.article_count ?? kpis.china_articles ?? 0
  const prevArticles = isMonthly ? kpis.prev_month_articles : kpis.prev_week_articles
  const delta = kpis.delta
  const majorEvents = kpis.major_events ?? 0
  const reportingCountries = kpis.reporting_countries ?? 0
  const classifiedCount =
    v1Global?.classified_count ??
    (v1Global ? v1Global.positive_count + v1Global.neutral_count + v1Global.negative_count : 0)
  const unclassifiedCount = v1Global?.unclassified_count ?? 0
  const stanceCov = v1Global?.stance_coverage_rate ?? null

  return (
    <div className="intel-page" style={{ gap: '0.9rem', marginBottom: '1.25rem' }}>
      <SectionCard
        title="A · Executive Overview"
        subtitle={`基于确定性 V1.0 ${isMonthly ? '月度' : '周度'}文章级统计快照（Unique Article Count，严格按 published_at 与信源国家归属）`}
      >
        <div className="intel-kpi-row">
          <div className="intel-kpi-card primary">
            <div className="intel-kpi-label">
              {isMonthly ? '本月' : '本周'}涉华唯一文章总量 (Article Count)
            </div>
            <div className="intel-kpi-value">{articleCount}</div>
            <div className="intel-kpi-sub">
              较{isMonthly ? '上月' : '上周'}{' '}
              {delta != null ? `${delta >= 0 ? '+' : ''}${delta}` : '—'}
              {prevArticles != null ? ` · ${isMonthly ? '上月' : '上周'}同期 ${prevArticles}` : ''}
            </div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">高重要事件数</div>
            <div className="intel-kpi-value">{majorEvents}</div>
            <div className="intel-kpi-sub">重要度 ≥ 0.7 · 当期重点事件</div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">报道国家数</div>
            <div className="intel-kpi-value">{reportingCountries}</div>
            <div className="intel-kpi-sub">当期涉华发稿国家</div>
          </div>
          <div className="intel-kpi-card">
            <div className="intel-kpi-label">Stance Coverage Rate</div>
            <div className="intel-kpi-value">{fmtPct(stanceCov)}</div>
            <div className="intel-kpi-sub">
              已分类 {classifiedCount} · Unclassified {unclassifiedCount}
            </div>
          </div>
        </div>

        <div style={{ marginTop: '0.9rem' }}>
          <div className="intel-header-row" style={{ marginBottom: '0.35rem' }}>
            <strong style={{ fontSize: '0.88rem' }}>
              整体对华立场分布（target: china_mainland）
            </strong>
            <Link to="/stance" className="muted small">
              进入情感与立场分析 →
            </Link>
          </div>
          <StanceBar
            positiveRate={v1Global?.positive_rate ?? null}
            neutralRate={v1Global?.neutral_rate ?? null}
            negativeRate={v1Global?.negative_rate ?? null}
          />
        </div>
      </SectionCard>
    </div>
  )
}
