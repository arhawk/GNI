import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  analyzeReport,
  fetchDailyReport,
  fetchMonthlyReport,
  fetchReportCalendar,
  fetchWeeklyReport,
  type DailyReport,
  type PeriodReport,
  type ReportCalendarDay,
  type V1StatsByScope,
} from '../api'
import {
  CrossCountryAnalysisBlock,
  EventInterpretationCards,
  FindingsGrid,
  IntelligenceHeader,
  OutlookSignalsPanel,
  StanceAnalysisBlock,
  TopicTrendAnalysisBlock,
} from '../components/narrative'
import {
  EventRiskTable,
  StanceMatrixTable,
  TrendDeltaTable,
} from '../components/tables'
import {
  fetchDashboard,
  type DashboardPayload,
} from '../apiV2'
import { useEvidenceDrawer } from '../components/EvidenceContext'
import {
  ClassificationBadge as IntelClassificationBadge,
  fmtDateTime,
  StanceBar,
} from '../components/StateBlocks'
import {
  EvidenceRefButtons,
  filterNewAnalyticalInferences,
  filterNewObservedFacts,
  mergeDailyEvents,
  VolumeTrendStrip,
} from '../components/reports/DailySectionHelpers'
import { ExecutiveOverview, PeriodExecutiveOverview } from '../components/reports/ExecutiveOverview'
import {
  CuratedEvidencePanel,
  ReportExportBar,
} from '../components/reports/ReportViewChrome'
import {
  QualityGateBanner,
  StanceStackedBar,
  TrendLineChart,
  WindowSpecBadge,
} from '../components/reports/ReportVisualizations'

type Tab = 'daily' | 'weekly' | 'monthly'

export const DEFAULT_REPORT_DATE = '2026-11-26'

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

function shiftMonth(ym: string, delta: number): string {
  const [y, m] = ym.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1 + delta, 1))
  return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, '0')}`
}

function shiftDay(ymd: string, deltaDays: number): string {
  const [y, m, d] = ymd.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays))
  return dt.toISOString().slice(0, 10)
}

export function ReportsPage() {
  const initialDay = useMemo(() => DEFAULT_REPORT_DATE, [])
  const [tab, setTab] = useState<Tab>('daily')
  const [selectedDate, setSelectedDate] = useState<string>(initialDay)
  const [calendarMonth, setCalendarMonth] = useState<string>(initialDay.slice(0, 7))
  const [calendarDays, setCalendarDays] = useState<ReportCalendarDay[]>([])
  const [calendarOpen, setCalendarOpen] = useState<boolean>(false)
  const [calendarView, setCalendarView] = useState<'day' | 'month'>('day')
  const calendarAnchorRef = useRef<HTMLDivElement | null>(null)
  const [data, setData] = useState<DailyReport | null>(null)
  const [dashboardData, setDashboardData] = useState<DashboardPayload | null>(null)
  const [dashboardLoading, setDashboardLoading] = useState(false)
  const [dashboardFailed, setDashboardFailed] = useState(false)
  const [period, setPeriod] = useState<PeriodReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analyzeError, setAnalyzeError] = useState<string | null>(null)
  const [showCoverageDetail, setShowCoverageDetail] = useState(false)

  useEffect(() => {
    fetchReportCalendar(calendarMonth)
      .then((res) => setCalendarDays(res.days || []))
      .catch(() => setCalendarDays([]))
  }, [calendarMonth])

  useEffect(() => {
    if (!calendarOpen) return
    function onDocClick(e: MouseEvent) {
      if (calendarAnchorRef.current && !calendarAnchorRef.current.contains(e.target as Node)) {
        setCalendarOpen(false)
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') setCalendarOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [calendarOpen])

  useEffect(() => {
    setError(null)
    setAnalyzeError(null)
    setData(null)
    setDashboardData(null)
    setDashboardLoading(false)
    setDashboardFailed(false)
    setPeriod(null)
    if (tab === 'daily') {
      fetchDailyReport(selectedDate)
        .then((payload) => {
          const v4 =
            payload?.schema_version === 'daily_report_schema_v4' &&
            payload?.sections?.overview_stats != null &&
            payload?.sections?.summary?.risk_banner != null
          if (!v4) {
            setError(
              `日报空壳/旧版（收到 ${payload?.schema_version || 'unknown'}，缺 overview_stats 或 risk_banner）。请重启 gni api serve 加载 daily_report_schema_v4，勿继续渲染空五段。`,
            )
            return
          }
          setData(payload)
        })
        .catch((e: Error) => setError(e.message))
      setDashboardLoading(true)
      fetchDashboard(selectedDate, 14)
        .then((dash) => {
          setDashboardData(dash)
          setDashboardFailed(false)
        })
        .catch(() => {
          setDashboardData(null)
          setDashboardFailed(true)
        })
        .finally(() => setDashboardLoading(false))
      return
    }
    const loader =
      tab === 'weekly'
        ? fetchWeeklyReport(selectedDate)
        : fetchMonthlyReport({ end: selectedDate })
    loader
      .then((payload) => setPeriod(payload))
      .catch((e: Error) => setError(e.message))
  }, [tab, selectedDate])

  async function triggerAnalyze(
    reportType: Tab,
    opts: { force?: boolean; tasks?: string[] },
  ) {
    setAnalyzing(true)
    setAnalyzeError(null)
    try {
      const updated = await analyzeReport<DailyReport | PeriodReport>(reportType, {
        period: selectedDate,
        force: opts.force,
        tasks: opts.tasks,
      })
      if (reportType === 'daily') {
        setData(updated as DailyReport)
      } else {
        setPeriod(updated as PeriodReport)
      }
    } catch (e) {
      setAnalyzeError(e instanceof Error ? e.message : String(e))
    } finally {
      setAnalyzing(false)
    }
  }

  const windowHint =
    tab === 'daily'
      ? `日报口径：${selectedDate}`
      : tab === 'weekly'
        ? `近 7 日滚动周报：${shiftDay(selectedDate, -6)} ～ ${selectedDate}`
        : `近 30 日滚动月报：${shiftDay(selectedDate, -29)} ～ ${selectedDate}`

  return (
    <div className="panel report-page">
      <div className="report-topbar">
        <div className="report-tabs">
          <button type="button" className={tab === 'daily' ? 'active' : ''} onClick={() => setTab('daily')}>
            每日简报
          </button>
          <button type="button" className={tab === 'weekly' ? 'active' : ''} onClick={() => setTab('weekly')}>
            每周分析
          </button>
          <button
            type="button"
            className={tab === 'monthly' ? 'active' : ''}
            onClick={() => setTab('monthly')}
          >
            每月研判
          </button>
        </div>
        <div className="report-date-anchor" ref={calendarAnchorRef}>
          <span className="muted small report-window-hint">{windowHint}</span>
          <button
            type="button"
            className="report-date-trigger"
            aria-expanded={calendarOpen}
            aria-haspopup="dialog"
            onClick={() => {
              setCalendarOpen((v) => {
                const next = !v
                if (next) setCalendarView('day')
                return next
              })
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3" y="4" width="18" height="18" rx="2" />
              <line x1="16" y1="2" x2="16" y2="6" />
              <line x1="8" y1="2" x2="8" y2="6" />
              <line x1="3" y1="10" x2="21" y2="10" />
            </svg>
            <span>{selectedDate}</span>
            <span aria-hidden="true">{calendarOpen ? '▴' : '▾'}</span>
          </button>

          {calendarOpen && (
            <ReportCalendarPopover
              month={calendarMonth}
              days={calendarDays}
              selectedDate={selectedDate}
              view={calendarView}
              onChangeView={setCalendarView}
              onChangeMonth={setCalendarMonth}
              onSelectDate={(d) => {
                setSelectedDate(d)
                const ym = d.slice(0, 7)
                if (ym !== calendarMonth) setCalendarMonth(ym)
                setCalendarOpen(false)
              }}
            />
          )}
        </div>
      </div>

      {error && <p className="error">加载失败: {error}</p>}
      {tab === 'daily' && !error && !data && <p className="muted">加载 Daily Brief…</p>}
      {tab === 'daily' && data && (
        <DailyBrief
          data={data}
          dashboardData={dashboardData}
          dashboardLoading={dashboardLoading}
          dashboardFailed={dashboardFailed}
          selectedDate={selectedDate}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={(force) => triggerAnalyze('daily', { force })}
          onRetryFailed={(tasks) => triggerAnalyze('daily', { tasks, force: true })}
          showCoverageDetail={showCoverageDetail}
          setShowCoverageDetail={setShowCoverageDetail}
        />
      )}
      {(tab === 'weekly' || tab === 'monthly') && !error && !period && (
        <p className="muted">加载{tab === 'weekly' ? '周报' : '月报'}…</p>
      )}
      {(tab === 'weekly' || tab === 'monthly') && period && (
        <PeriodBrief
          data={period}
          tab={tab}
          selectedDate={selectedDate}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={(force) => triggerAnalyze(tab, { force })}
          onRetryFailed={(tasks) => triggerAnalyze(tab, { tasks, force: true })}
        />
      )}
    </div>
  )
}

const WEEKDAYS_ZH = ['一', '二', '三', '四', '五', '六', '日']

export function ReportCalendarPopover({
  month,
  days,
  selectedDate,
  view,
  onChangeView,
  onChangeMonth,
  onSelectDate,
}: {
  month: string
  days: ReportCalendarDay[]
  selectedDate: string
  view: 'day' | 'month'
  onChangeView: (v: 'day' | 'month') => void
  onChangeMonth: (m: string) => void
  onSelectDate: (d: string) => void
}) {
  const [y, m] = month.split('-').map(Number)
  const firstDow = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7
  const blanks = Array.from({ length: firstDow }, (_, i) => i)
  const daysInMonth = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const countByDate = new Map(days.map((d) => [d.date, d]))
  const monthCells = Array.from({ length: daysInMonth }, (_, i) => {
    const date = `${y}-${String(m).padStart(2, '0')}-${String(i + 1).padStart(2, '0')}`
    const item = countByDate.get(date)
    return {
      date,
      dayNum: i + 1,
      total: item?.total_articles ?? 0,
      china: item?.china_articles ?? 0,
    }
  })

  return (
    <div className="report-cal-popover" role="dialog" aria-label="选择报告日期">
      <div className="report-cal-head">
        <button
          type="button"
          className="report-cal-btn"
          onClick={() => onChangeMonth(shiftMonth(month, view === 'day' ? -1 : -12))}
          aria-label={view === 'day' ? '上个月' : '上一年'}
        >
          ◀
        </button>
        <button
          type="button"
          className="report-cal-mode-btn"
          onClick={() => onChangeView(view === 'day' ? 'month' : 'day')}
          title="点击在日视图与月视图之间切换"
        >
          {view === 'day' ? `${y}年${String(m).padStart(2, '0')}月 ▾` : `${y}年 ▴`}
        </button>
        <button
          type="button"
          className="report-cal-btn"
          onClick={() => onChangeMonth(shiftMonth(month, view === 'day' ? 1 : 12))}
          aria-label={view === 'day' ? '下个月' : '下一年'}
        >
          ▶
        </button>
      </div>

      {view === 'day' ? (
        <>
          <div className="report-cal-dow-row">
            {WEEKDAYS_ZH.map((w) => (
              <span key={w}>{w}</span>
            ))}
          </div>
          <div className="report-cal-grid">
            {blanks.map((b) => (
              <div key={`b-${b}`} />
            ))}
            {monthCells.map((item) => {
              const isSelected = item.date === selectedDate
              const hasNews = item.total > 0
              return (
                <button
                  key={item.date}
                  type="button"
                  className={`report-cal-cell${isSelected ? ' selected' : ''}${hasNews ? ' has-news' : ''}`}
                  onClick={() => onSelectDate(item.date)}
                  title={`${item.date} · 总新闻 ${item.total} 篇 · 涉华 ${item.china} 篇`}
                >
                  <span className="report-cal-day">{item.dayNum}</span>
                  <span className="report-cal-count">{hasNews ? item.total : '·'}</span>
                </button>
              )
            })}
          </div>
        </>
      ) : (
        <div className="report-cal-month-grid">
          {Array.from({ length: 12 }, (_, idx) => {
            const mm = idx + 1
            const isActive = mm === m
            return (
              <button
                key={mm}
                type="button"
                className={`report-cal-month-cell${isActive ? ' active' : ''}`}
                onClick={() => {
                  onChangeMonth(`${y}-${String(mm).padStart(2, '0')}`)
                  onChangeView('day')
                }}
              >
                {mm}月
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

function PeriodBrief({
  data,
  tab,
  selectedDate,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  data: PeriodReport
  tab: 'weekly' | 'monthly'
  selectedDate: string
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
}) {
  const isMonthly = tab === 'monthly'
  const s = data.sections as {
    v1_stats?: V1StatsByScope
    v1_stats_prev?: V1StatsByScope
    historical_v1_stats?: Array<Record<string, unknown>>
    country_profiles?: Array<Record<string, unknown>>
    narrative_landscape?: {
      dominant_frames?: Array<{ frame: string; count: number }>
      emerging_frames?: Array<{ frame: string; this_month: number; last_month: number }>
      fading_frames?: Array<{ frame: string; this_month: number; last_month: number }>
      note?: string
    }
    summary?: {
      overview_text?: string
      kpis?: Record<string, number>
      source_buckets?: Record<string, number>
      outlook?: string
    }
    major_events?: Array<Record<string, unknown>>
    topic_trends?: Array<Record<string, unknown>>
    event_evolution?: Array<Record<string, unknown>>
    cross_country_narrative?: unknown
    sentiment_stance?: { note?: string; by_country_sentiment?: Record<string, Record<string, number>> }
    signals?: Array<Record<string, unknown>>
    quality?: { notes?: string[]; months_with_history?: number; missing_months?: string[] }
  }
  const nar = data.narratives || {}
  const kpis = s.summary?.kpis || {}
  const assessments = data.assessments || {}
  const assessmentsMeta = data.assessments_meta
  const pkgRefs = (data.report_package as { evidence_refs?: Array<Record<string, unknown>> } | undefined)?.evidence_refs

  return (
    <article className="daily-brief">
      <header className="brief-hero">
        <ReportExportBar cadence={tab} period={data.period} selectedDate={selectedDate} />
        <h1>
          {isMonthly ? '每月战略研判 · Monthly Strategic Review' : '每周变化分析 · Weekly Intelligence Report'}
        </h1>
        <WindowSpecBadge spec={data.window_spec} />
        <QualityGateBanner gate={data.quality_gate} />
        <p className="callout">{data.disclaimer}</p>
        {!assessments.overall_situation_assessment && <p>{s.summary?.overview_text || nar.executive}</p>}
      </header>

      <PeriodExecutiveOverview cadence={tab} v1Global={s.v1_stats?.global} kpis={kpis} />

      <section className="brief-section">
        <h2>{isMonthly ? '1 · 月度战略总评（Monthly Executive Assessment）' : '1 · 周度综合研判（Weekly Executive Summary）'}</h2>
        <IntelligenceHeader
          assessments={assessments}
          assessmentsMeta={assessmentsMeta}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={onGenerate}
          onRetryFailed={onRetryFailed}
          title={isMonthly ? '月度战略总评与核心发现' : '周度核心变化与综合研判（本周 vs 上周）'}
        />
        <CuratedEvidencePanel refs={pkgRefs as never} />
      </section>

      {(s.historical_v1_stats || []).length > 0 && (
        <section className="brief-section">
          <h2>{isMonthly ? '2 · 全球关注格局与近 6 个月文章级重算序列' : '2 · 近 4 周文章级重算趋势序列'}</h2>
          {data.visualizations?.trend_line && (
            <div style={{ marginBottom: '0.75rem' }}>
              <TrendLineChart data={data.visualizations.trend_line} />
            </div>
          )}
          <p className="muted small">
            {isMonthly
              ? '所有月度统计均直接基于文章级 V1.0 口径重算（不合并周报）；缺失月份如实标 0，不伪装成趋势。'
              : '近 4 周逐周 V1.0 文章级统计；缺失周如实标 0，不伪装成趋势。'}
          </p>
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>{isMonthly ? '月份' : '周期'}</th>
                  <th className="gni-num">唯一文章数</th>
                  <th className="gni-num">正面 %</th>
                  <th className="gni-num">中性 %</th>
                  <th className="gni-num">负面 %</th>
                  <th className="gni-num">立场覆盖率</th>
                </tr>
              </thead>
              <tbody>
                {(s.historical_v1_stats || []).map((row, idx) => (
                  <tr key={String(row.month || row.label || idx)}>
                    <td className="gni-mono">{String(row.month || row.label || '—')}</td>
                    <td className="gni-num">
                      <strong>{String(row.article_count ?? 0)}</strong>
                    </td>
                    <td className="gni-num">{row.positive_pct != null ? `${row.positive_pct}%` : '—'}</td>
                    <td className="gni-num">{row.neutral_pct != null ? `${row.neutral_pct}%` : '—'}</td>
                    <td className="gni-num">{row.negative_pct != null ? `${row.negative_pct}%` : '—'}</td>
                    <td className="gni-num">
                      {row.stance_coverage_pct != null ? `${row.stance_coverage_pct}%` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="brief-section">
        <h2>{isMonthly ? '3 · 重大事件回顾（Major Event Retrospective）' : '3 · 本周重点事件与演化（Major Event Evolution）'}</h2>
        <EventInterpretationCards
          assessment={assessments.event_analysis}
          heading={isMonthly ? '月度重大事件阶段性回顾' : '本周事件演化分析（事件本体 vs 媒体关注 vs 跟进时间）'}
        />
        {!isMonthly && (s.event_evolution || []).length > 0 && (
          <div className="gni-table-wrap" style={{ marginTop: '0.6rem' }}>
            <table className="gni-table">
              <thead>
                <tr>
                  <th>事件</th>
                  <th className="gni-num">本周篇数</th>
                  <th className="gni-num">上周篇数</th>
                  <th>覆盖国家</th>
                  <th>报道增量说明</th>
                </tr>
              </thead>
              <tbody>
                {(s.event_evolution || []).map((ev, idx) => (
                  <tr key={String(ev.event_id || idx)}>
                    <td>
                      <Link to={`/events/${String(ev.event_id || '')}`}>{String(ev.title || '—')}</Link>
                    </td>
                    <td className="gni-num">
                      <strong>{String(ev.this_week_articles ?? 0)}</strong>
                    </td>
                    <td className="gni-num muted">{String(ev.prev_week_articles ?? 0)}</td>
                    <td className="small">{Array.isArray(ev.countries) ? ev.countries.join(', ') : '—'}</td>
                    <td className="small muted">{String(ev.coverage_focus_note || '')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <details style={{ marginTop: '0.5rem' }}>
          <summary className="muted small">
            查看窗口内全部重点事件列表（{(s.major_events || []).length}）
          </summary>
          <ul className="event-list">
            {(s.major_events || []).slice(0, 10).map((ev) => (
              <li key={String(ev.event_id || ev.id)}>
                {ev.href ? (
                  <Link to={String(ev.href)}>{String(ev.title)}</Link>
                ) : (
                  String(ev.title)
                )}{' '}
                <span className="muted small">
                  · 重要度 {String(ev.importance_score ?? '—')} · 关联 {String(ev.article_count ?? 0)} 篇
                </span>
              </li>
            ))}
            {(s.major_events || []).length === 0 && <li className="muted">窗口内无事件卡</li>}
          </ul>
        </details>
      </section>

      <section className="brief-section">
        <h2>{isMonthly ? '4 · 长期议题结构与趋势（Topic Trends）' : '4 · 议题趋势变化解释（Topic Trend Interpretation）'}</h2>
        <TopicTrendAnalysisBlock
          assessment={assessments.topic_analysis}
          title={isMonthly ? '长期议题结构变化与持续性分析' : '本周 vs 上周议题变化原因解释'}
          dataSlot={
            s.v1_stats && s.v1_stats_prev ? (
              <TrendDeltaTable
                current={s.v1_stats.topics || []}
                previous={s.v1_stats_prev.topics || []}
                dimensionLabel="15 议题（量变与态度变分离）"
                showBoard
              />
            ) : undefined
          }
        />
      </section>

      <section className="brief-section">
        <h2>
          {isMonthly
            ? '5 · 国别媒体画像与叙事格局（Country-Level & Narrative Landscape）'
            : '5 · 跨国叙事横向比较（Cross-country Narrative Comparison）'}
        </h2>
        <CrossCountryAnalysisBlock
          assessment={assessments.country_comparison}
          title={isMonthly ? '国别监测媒体画像与主导/新兴叙事格局' : '同事件 / 同议题跨国叙事比较'}
          dataSlot={
            isMonthly ? (
              <div>
                {(s.country_profiles || []).length > 0 && (
                  <div className="gni-table-wrap">
                    <table className="gni-table">
                      <thead>
                        <tr>
                          <th>国家</th>
                          <th className="gni-num">本月篇数</th>
                          <th className="gni-num">环比 Δ</th>
                          <th className="gni-num">负面率</th>
                          <th className="gni-num">覆盖率</th>
                          <th>样本状态</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(s.country_profiles || []).map((cp) => (
                          <tr key={String(cp.country_id)}>
                            <td>
                              <Link to={`/countries?c=${encodeURIComponent(String(cp.country_id))}`}>
                                <strong>{String(cp.country_id)}</strong>
                              </Link>
                            </td>
                            <td className="gni-num">{String(cp.article_count ?? 0)}</td>
                            <td className="gni-num">{String(cp.delta ?? 0)}</td>
                            <td className="gni-num">{fmtPct(cp.negative_rate as number | null)}</td>
                            <td className="gni-num">{fmtPct(cp.stance_coverage_rate as number | null)}</td>
                            <td className="small muted">{cp.sample_sufficient ? '可用' : '样本不足'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {s.narrative_landscape && (
                  <div className="gni-two-col" style={{ marginTop: '0.6rem' }}>
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">主导叙事框架（Dominant）</div>
                      <div className="small">
                        {(s.narrative_landscape.dominant_frames || [])
                          .slice(0, 6)
                          .map((f) => `${f.frame} (${f.count})`)
                          .join(' · ') || '—'}
                      </div>
                    </div>
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">新兴 / 减弱框架（Emerging vs Fading）</div>
                      <div className="small">
                        升温：
                        {(s.narrative_landscape.emerging_frames || [])
                          .slice(0, 4)
                          .map((f) => `${f.frame} (${f.last_month}→${f.this_month})`)
                          .join(' · ') || '—'}
                      </div>
                      <div className="muted small">
                        减弱：
                        {(s.narrative_landscape.fading_frames || [])
                          .slice(0, 4)
                          .map((f) => `${f.frame} (${f.last_month}→${f.this_month})`)
                          .join(' · ') || '—'}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ) : Array.isArray(s.cross_country_narrative) && s.cross_country_narrative.length > 0 ? (
              <div className="gni-table-wrap">
                <table className="gni-table">
                  <thead>
                    <tr>
                      <th>热门主题</th>
                      <th>各国主要报道框架（按篇数）</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(s.cross_country_narrative as Array<{ topic: string; by_country?: Record<string, Array<{ frame: string; count: number }>> }>).map(
                      (row) => (
                        <tr key={row.topic}>
                          <td>
                            <strong>{row.topic}</strong>
                          </td>
                          <td className="small">
                            {Object.entries(row.by_country || {})
                              .map(([cid, frames]) => `${cid}: ${frames.map((f) => `${f.frame}(${f.count})`).join(', ')}`)
                              .join(' ｜ ') || '—'}
                          </td>
                        </tr>
                      ),
                    )}
                  </tbody>
                </table>
              </div>
            ) : undefined
          }
        />
      </section>

      <section className="brief-section">
        <h2>{isMonthly ? '6 · 长期对华立场趋势（Long-term Stance Trends）' : '6 · 情感与对华立场变化（Sentiment & Stance Changes）'}</h2>
        {data.visualizations?.stance_stacked && (
          <div style={{ marginBottom: '0.75rem' }}>
            <StanceStackedBar data={data.visualizations.stance_stacked} />
          </div>
        )}
        <StanceAnalysisBlock
          assessment={assessments.sentiment_stance_analysis}
          title={isMonthly ? '长期对华立场演变与单事件冲击辨析' : '周度对华立场比例 vs 绝对数量变化解读'}
          dataSlot={s.v1_stats ? <V1StatsBlock v1={s.v1_stats} /> : undefined}
        />
        <p className="muted small">{s.sentiment_stance?.note}</p>
      </section>

      <section className="brief-section">
        <h2>{isMonthly ? '7 · 战略风险信号与条件性展望（Strategic Signals & Outlook）' : '7 · 新兴风险与下周监测重点（Emerging Signals & Next Week）'}</h2>
        <OutlookSignalsPanel
          assessment={assessments.outlook_assessment || assessments.risk_signal_assessment}
          heading={isMonthly ? '战略风险信号与下月条件性展望' : '持续性异常、跨国扩散信号与下周监测清单'}
        />
        {!assessments.outlook_assessment && !assessments.risk_signal_assessment && (
          <>
            <p>{nar.signals}</p>
            {s.summary?.outlook && <p className="callout">{s.summary.outlook}</p>}
          </>
        )}
        <details style={{ marginTop: '0.5rem' }}>
          <summary className="muted small">查看规则引擎原始信号（{(s.signals || []).length}）</summary>
          <ul className="event-list">
            {(s.signals || []).slice(0, 6).map((sig) => (
              <li key={String(sig.id)}>
                <strong>{String(sig.title)}</strong>
                <div className="muted small">{String(sig.summary || '')}</div>
              </li>
            ))}
          </ul>
        </details>
      </section>

    </article>
  )
}

function DailyBrief({
  data,
  dashboardData,
  dashboardLoading,
  dashboardFailed,
  selectedDate,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
  showCoverageDetail,
  setShowCoverageDetail,
}: {
  data: DailyReport
  dashboardData: DashboardPayload | null
  dashboardLoading: boolean
  dashboardFailed: boolean
  selectedDate: string
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
  showCoverageDetail: boolean
  setShowCoverageDetail: (v: boolean) => void
}) {
  const { openEvidence } = useEvidenceDrawer()
  const s = data.sections
  const summary = s.summary
  const nar = data.narratives || {}
  const connectedN = data.connected?.countries ?? data.country_scope?.length ?? 0

  const stats = s.overview_stats
  const risk = summary.risk_banner
  const assessments = data.assessments || {}
  const assessmentsMeta = data.assessments_meta

  // Executive Judgments & Key Watchlist for Executive Overview (deduplicated against Ch1)
  const dashAssess = dashboardData?.executive_assessment
  const hasPrimaryExecAssessment = Boolean(assessments.overall_situation_assessment)
  const dashFallbackFindings = !hasPrimaryExecAssessment ? (dashAssess?.key_findings || []) : []
  const execJudgments = useMemo(() => {
    const pkgJudgments = data.report_package?.executive_judgments || []
    if (pkgJudgments.length > 0) return pkgJudgments
    return (assessments.overall_situation_assessment?.key_findings || []).slice(0, 4).map((f) => ({
      finding_id: f.finding_id,
      title: f.title,
      conclusion: f.conclusion,
      key_fact: f.observation?.description || f.conclusion,
      change_direction: f.context?.historical_comparison || f.context?.baseline || '',
      importance: f.importance,
      information_type: f.information_type,
      classification: f.classification,
      research_relevance: f.research_relevance,
      confidence: f.confidence,
      confidence_basis: f.confidence_basis,
      evidence_refs: f.evidence_refs,
    }))
  }, [data.report_package?.executive_judgments, assessments.overall_situation_assessment?.key_findings])

  const execJudgmentKeys = useMemo(() => {
    const keys = new Set<string>()
    for (const j of execJudgments) {
      const k = (j.finding_id || j.title || '').trim().toLowerCase()
      if (k) keys.add(k)
    }
    return keys
  }, [execJudgments])

  const execWatchlist = useMemo(() => {
    const pkgWatch = data.report_package?.key_watchlist || []
    if (pkgWatch.length > 0) return pkgWatch
    const fallbackWatch = dashAssess?.watch_items || []
    return fallbackWatch.slice(0, 5).map((w, idx) =>
      typeof w === 'string'
        ? { id: `dash-w-${idx}`, observation_object: w, time_certainty: 'undated' as const }
        : {
            id: `dash-w-${idx}`,
            observation_object: String(w.observation_object || w.title || w.item || w.signal || '观察项'),
            signal: String(w.signal || ''),
            time_certainty: String(w.time_certainty || 'undated'),
            expected_time: String(w.expected_time || ''),
            potential_trigger: String(w.trigger_condition || w.potential_trigger || ''),
          },
    )
  }, [data.report_package?.key_watchlist, dashAssess?.watch_items])

  // Chapter 2: deterministic 14d trend + change attribution + change_detection_assessment
  const globalStance = s.v1_stats?.global
  const dashStanceDist = dashboardData?.executive_overview?.stance_distribution
  const topicOverlapNote = dashboardData?.global_attention?.topic_overlap_note
  const dailyTrendSeries =
    s.daily_volume_trend && s.daily_volume_trend.length > 0
      ? s.daily_volume_trend.map((d) => ({ date: d.date, china_articles: d.article_count }))
      : dashboardData?.global_attention?.volume_trend
  const changeAssessment = assessments.change_detection_assessment
  const changeAttribution = s.change_attribution

  // Dashboard D merge (strictly keyed by event_id; report fields take priority, dashboard fills missing fields & unique events)
  const mergedEvents = useMemo(
    () => mergeDailyEvents(s.major_events || [], dashboardData?.key_developments || []),
    [s.major_events, dashboardData?.key_developments],
  )

  // Dashboard E merge (strict Fact vs Inference separation with exact-key dedup)
  const outlookAssessment = assessments.outlook_assessment || assessments.risk_signal_assessment
  const extraObservedFacts = useMemo(
    () => filterNewObservedFacts(s.anomalies || [], dashboardData?.emerging_signals?.observed_facts || []),
    [s.anomalies, dashboardData?.emerging_signals?.observed_facts],
  )
  const extraAnalyticalInferences = useMemo(
    () => filterNewAnalyticalInferences(dashboardData?.emerging_signals?.analytical_inferences || [], outlookAssessment),
    [dashboardData?.emerging_signals?.analytical_inferences, outlookAssessment],
  )
  const totalFactCount = (s.anomalies || []).length + extraObservedFacts.length

  return (
    <div className="daily-brief daily-brief-v4">
      <header className="brief-header">
        <ReportExportBar cadence="daily" period={data.period} selectedDate={selectedDate} />
        <div className="brief-eyebrow">DAILY BRIEF · 全局涉华态势 + 情报研判</div>
        <h1>全球对华监测 · 日报</h1>
        <p className="muted small">
          当前接入 {connectedN} 国
          {data.connected?.active_sources != null ? ` · 活跃源 ${data.connected.active_sources}` : ''} · {data.period}
        </p>
        <WindowSpecBadge spec={data.window_spec} />
        <QualityGateBanner gate={data.quality_gate} />
        <p className="callout">{data.disclaimer}</p>
      </header>

      <ExecutiveOverview
        overview={dashboardData?.executive_overview}
        judgments={execJudgments}
        watchlist={execWatchlist}
        hasAssessments={hasPrimaryExecAssessment}
        loading={dashboardLoading}
        failed={dashboardFailed}
      />

      <section className="brief-section">
        <h2>1 · 全局态势与综合研判（Global Situation &amp; Intelligence Judgment）</h2>
        <IntelligenceHeader
          assessments={assessments}
          assessmentsMeta={assessmentsMeta}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={onGenerate}
          onRetryFailed={onRetryFailed}
          title="当日全局涉华态势与核心变化研判"
          excludeFindingKeys={execJudgmentKeys}
        />
        <div className={`risk-banner ${risk?.has_high_risk ? 'hot' : 'calm'}`} style={{ marginTop: '0.6rem' }}>
          规则关键词初筛：{risk?.text || nar.risk || '—'}
        </div>
        {hasPrimaryExecAssessment ? (
          <details style={{ marginTop: '0.5rem' }}>
            <summary className="muted small">查看规则基线摘要（置信度：{summary.confidence || '—'}）</summary>
            <p className="brief-lede">{summary.judgment_text || nar.executive || summary.overview_text}</p>
            <ol className="brief-changes">
              {(summary.top_changes || []).map((c) => (
                <li key={c.title}>
                  {c.href ? <Link to={c.href}>{c.title}</Link> : <strong>{c.title}</strong>}
                  <span className="muted"> — {c.summary}</span>
                </li>
              ))}
            </ol>
          </details>
        ) : (
          <>
            <p className="brief-lede">
              {summary.judgment_text || nar.executive || summary.overview_text || dashAssess?.overall_situation}
            </p>
            {summary.confidence && (
              <p className="muted small">规则研判置信度：{summary.confidence}</p>
            )}
            <ol className="brief-changes">
              {(summary.top_changes || []).map((c) => (
                <li key={c.title}>
                  {c.href ? <Link to={c.href}>{c.title}</Link> : <strong>{c.title}</strong>}
                  <span className="muted"> — {c.summary}</span>
                </li>
              ))}
            </ol>
            {dashFallbackFindings.length > 0 && (
              <div style={{ marginTop: '0.75rem' }}>
                <div className="muted small" style={{ marginBottom: '0.35rem' }}>
                  补充结构化发现（来源：dashboard executive_assessment）
                </div>
                {dashFallbackFindings.slice(0, 5).map((f, idx) => (
                  <div key={idx} className="intel-finding-item">
                    <div className="intel-header-row">
                      <strong>{f.title || `发现 ${idx + 1}`}</strong>
                      <IntelClassificationBadge kind={f.classification} />
                    </div>
                    <p className="small" style={{ margin: '0.35rem 0 0' }}>
                      {f.statement || f.summary}
                    </p>
                    <EvidenceRefButtons refs={f.evidence_refs} />
                  </div>
                ))}
              </div>
            )}
            {dashAssess?.evidence_refs && dashAssess.evidence_refs.length > 0 && (
              <EvidenceRefButtons refs={dashAssess.evidence_refs} />
            )}
          </>
        )}
      </section>

      <section className="brief-section">
        <div className="intel-header-row">
          <h2 style={{ margin: 0 }}>2 · 涉华报道量与对华立场分布</h2>
          <div className="intel-chip-row" style={{ margin: 0 }}>
            <Link to="/countries" className="muted small">
              多国对比 →
            </Link>
            <Link to="/topics" className="muted small">
              进入议题分析 →
            </Link>
            <Link to="/stance" className="muted small">
              进入情感与立场分析 →
            </Link>
          </div>
        </div>

        {(globalStance || dashStanceDist) && (
          <div style={{ marginTop: '0.7rem', marginBottom: '0.75rem' }}>
            <div className="intel-header-row" style={{ marginBottom: '0.35rem' }}>
              <strong style={{ fontSize: '0.88rem' }}>
                整体对华立场分布（target: {dashStanceDist?.target || 'china_mainland'}）
              </strong>
            </div>
            <StanceBar
              positiveRate={globalStance?.positive_rate ?? dashStanceDist?.positive_rate ?? null}
              neutralRate={globalStance?.neutral_rate ?? dashStanceDist?.neutral_rate ?? null}
              negativeRate={globalStance?.negative_rate ?? dashStanceDist?.negative_rate ?? null}
            />
            {dashStanceDist?.denominator_note && (
              <p className="muted small" style={{ marginTop: '0.3rem', marginBottom: 0 }}>
                {dashStanceDist.denominator_note}
              </p>
            )}
          </div>
        )}

        <VolumeTrendStrip series={dailyTrendSeries} trendDays={14} />

        {s.v1_stats && <V1StatsBlock v1={s.v1_stats} />}
        {topicOverlapNote && (
          <p className="muted small" style={{ marginTop: '-0.5rem' }}>
            {topicOverlapNote}
          </p>
        )}
        {stats?.media_type_counts_zh && (
          <p className="muted small">
            媒体类型：
            {Object.entries(stats.media_type_counts_zh)
              .map(([k, v]) => `${k} ${v}`)
              .join(' · ') || '—'}
          </p>
        )}

        {(changeAssessment || (changeAttribution && changeAttribution.summary_lines.length > 0)) && (
          <div className="gni-intel-panel" style={{ marginTop: '0.85rem' }}>
            <div className="gni-intel-panel-head">
              <h3>数据变化归因解释（Change Attribution）</h3>
              <span className="muted small">
                回答：哪个指标变化 / 变化幅度 / 贡献国家与议题 / 是否少数事件或信源集中 / 是否需持续观察
              </span>
            </div>
            {changeAssessment?.executive_summary && (
              <p className="gni-intel-summary">{changeAssessment.executive_summary}</p>
            )}
            {changeAttribution && changeAttribution.summary_lines.length > 0 && (
              <div className="gni-kv-box" style={{ marginBottom: changeAssessment?.key_findings?.length ? '0.6rem' : 0 }}>
                <div className="gni-kv-label">确定性统计归因（V1.0 基线）</div>
                <ul className="event-list" style={{ margin: 0 }}>
                  {changeAttribution.summary_lines.map((line, i) => (
                    <li key={i} className="small">
                      {line}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {changeAssessment && (changeAssessment.key_findings || []).length > 0 && (
              <FindingsGrid findings={changeAssessment.key_findings} />
            )}
          </div>
        )}
      </section>

      <section className="brief-section">
        <div className="brief-section-head">
          <div className="intel-header-row" style={{ width: '100%' }}>
            <h2 style={{ margin: 0 }}>3 · 当日重点事件（深度解读 + 风险表）</h2>
            <Link to="/events" className="muted small">
              全部事件 →
            </Link>
          </div>
          <p className="muted small">主国｜媒体类型｜标题与事件时间｜覆盖｜对华立场｜风险；异动行左侧红条提示</p>
        </div>
        <EventInterpretationCards
          assessment={assessments.event_analysis}
          heading="当日重点事件研究模板卡（9 项研究维度）"
        />
        <EventRiskTable events={mergedEvents} />
        {(s.secondary_events || []).length > 0 && (
          <details className="secondary-events">
            <summary className="muted small">次要 / 弱对华相关事件（{s.secondary_events!.length}）</summary>
            <ul className="event-list">
              {s.secondary_events!.map((ev) => (
                <li key={ev.event_id}>
                  <Link to={ev.href || `/events/${ev.event_id}`}>{ev.title}</Link>
                  <span className="muted small">
                    {' '}
                    · 信号 {ev.china_signal_score ?? '—'} · {ev.risk_level || 'unmapped'}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
        {(s.orphan_headlines || []).length > 0 && (
          <div className="orphan-headlines">
            <h3>指纹外敏感标题</h3>
            <ul className="event-list">
              {s.orphan_headlines!.map((oh) => (
                <li key={String(oh.article_id)}>
                  <strong>{oh.title}</strong>
                  <span className="muted small">
                    {' '}
                    · {oh.country_id || '—'} · {oh.risk_level}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <button type="button" className="linkish" onClick={() => setShowCoverageDetail(!showCoverageDetail)}>
          {showCoverageDetail ? '收起事件证据明细' : `展开事件证据 / 覆盖明细（${mergedEvents.length}）`}
        </button>
        {showCoverageDetail &&
          mergedEvents.slice(0, 6).map((ev) => (
            <article key={`d-${ev.event_id}`} className="event-card">
              <div className="intel-header-row">
                <h3 style={{ margin: 0 }}>
                  <Link to={ev.href || `/events/${ev.event_id}`}>{ev.title}</Link>
                </h3>
                {ev.event_type && <span className="intel-badge">{ev.event_type}</span>}
              </div>
              <div className="muted small" style={{ marginTop: '0.25rem' }}>
                事件时间：{ev.event_time ? fmtDateTime(ev.event_time) : '时间未知'} ·{' '}
                {ev.coverage?.article_count ?? ev.evidence.length} 篇 ·{' '}
                {ev.coverage?.country_count ?? (ev.coverage?.countries?.length || 0)} 国
                {(ev.coverage?.countries || []).length > 0
                  ? ` (${(ev.coverage?.countries || []).join(', ')})`
                  : ''}
                {ev.coverage?.source_count != null ? ` · ${ev.coverage.source_count} 家媒体` : ''}
              </div>
              {ev.overview_text && <p className="muted small">{ev.overview_text}</p>}
              {ev.evidence.length > 0 ? (
                <div className="intel-chip-row">
                  {ev.evidence.slice(0, 4).map((evi) => (
                    <button
                      key={evi.article_id}
                      type="button"
                      className="intel-ev-btn"
                      onClick={() => openEvidence(evi.article_id)}
                    >
                      {evi.country_id ? `[${evi.country_id}] ` : ''}
                      {(evi.title || evi.article_id).slice(0, 32)}
                      {evi.stance ? ` · ${evi.stance}` : ''}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="muted small">暂无代表文章证据</p>
              )}
            </article>
          ))}
      </section>

      <section className="brief-section">
        <div className="intel-header-row">
          <h2 style={{ margin: 0 }}>4 · 舆情异动解释与明日监测重点</h2>
          <Link to="/narratives" className="muted small">
            叙事追踪 →
          </Link>
        </div>

        {/* Inference / Outlook zone */}
        <div style={{ marginTop: '0.65rem' }}>
          <OutlookSignalsPanel
            assessment={outlookAssessment}
            heading="异动解释与明日监测优先级（Anomaly Explanation & Tomorrow's Priorities）"
          />
          {extraAnalyticalInferences.length > 0 && (
            <div style={{ marginTop: '0.65rem' }}>
              <h3 style={{ margin: '0 0 0.4rem', fontSize: '0.92rem' }}>
                <IntelClassificationBadge kind="Inference" /> 分析推断与待验证风险信号（{extraAnalyticalInferences.length}）
              </h3>
              {extraAnalyticalInferences.slice(0, 5).map((item, idx) => (
                <div key={idx} className="intel-finding-item">
                  <div className="intel-header-row">
                    <strong>{String(item.title || '推断信号')}</strong>
                    <IntelClassificationBadge kind={String(item.classification || 'Inference')} />
                  </div>
                  <div className="muted small" style={{ marginTop: '0.25rem' }}>
                    {String(item.statement || item.summary || item.conclusion || '')}
                  </div>
                  {Array.isArray(item.evidence_refs) && (
                    <EvidenceRefButtons refs={item.evidence_refs as never} />
                  )}
                </div>
              ))}
            </div>
          )}
          {!outlookAssessment && extraAnalyticalInferences.length === 0 && (
            <p className="muted small" style={{ marginTop: '0.5rem' }}>
              暂无模型推断与条件性展望信号（运行 AI 情报解读后自动展示）。
            </p>
          )}
        </div>

        {/* Fact / Rule signals zone */}
        <details style={{ marginTop: '0.75rem' }} open={!outlookAssessment}>
          <summary className="muted small">
            <IntelClassificationBadge kind="Fact" /> 已观察到的事实与规则异动明细（{totalFactCount}）
          </summary>
          <ul className="event-list" style={{ marginTop: '0.45rem' }}>
            {(s.anomalies || []).map((a, idx) => (
              <li
                key={`anom-${String(a.id || a.event_id || a.title || idx)}`}
                className={a.kind === 'event_anomaly' ? 'row-anomaly-item' : undefined}
              >
                <span className={`sev sev-${a.severity === 'high' || a.risk_level === 'high' ? 'high' : 'medium'}`}>
                  {String(a.kind || 'signal')}
                </span>{' '}
                {a.href ? <Link to={String(a.href)}>{String(a.title)}</Link> : <strong>{String(a.title)}</strong>}
                <div className="muted small">
                  {String(a.summary || (Array.isArray(a.reasons) ? a.reasons.join('；') : '') || '')}
                </div>
              </li>
            ))}
            {extraObservedFacts.slice(0, 5).map((f, idx) => (
              <li key={`fact-${idx}`}>
                <span className={`sev sev-${f.severity === 'high' ? 'high' : 'medium'}`}>
                  {String(f.kind || 'rule_signal')}
                </span>{' '}
                <strong>{String(f.title || f.statement || '规则信号')}</strong>
                <div className="muted small">{String(f.summary || '')}</div>
              </li>
            ))}
            {totalFactCount === 0 && <li className="muted">当日无显著规则异动事实</li>}
          </ul>
        </details>
      </section>

      <section className="brief-section">
        <details>
          <summary className="muted small">
            数据覆盖与方法说明（Coverage &amp; Methodology · {data.period} · 纳入 {globalStance?.article_count ?? summary.kpis.china_articles} 篇）
          </summary>
          <div className="gni-two-col" style={{ marginTop: '0.5rem' }}>
            <div className="gni-kv-box">
              <div className="gni-kv-label">统计窗口与样本覆盖</div>
              <ul className="event-list" style={{ margin: 0 }}>
                <li className="small">
                  统计窗口：{data.period_start || '—'} 至 {data.period_end || '—'}（按 published_at）
                </li>
                <li className="small">
                  纳入去重涉华文章：{globalStance?.article_count ?? summary.kpis.china_articles} 篇 · 报道国家：
                  {summary.kpis.reporting_countries} 国 · 报道信源：{summary.kpis.reporting_sources} 家
                </li>
                <li className="small">
                  对华立场覆盖率：{fmtPct(globalStance?.stance_coverage_rate)}（Unclassified{' '}
                  {globalStance?.unclassified_count ?? 0} 篇，不计入正中负比例分母）
                </li>
                {(s.quality?.countries_without_sample || []).length > 0 && (
                  <li className="muted small">
                    当日无样本国家：{(s.quality?.countries_without_sample || []).join(', ')}
                  </li>
                )}
              </ul>
            </div>
            <div className="gni-kv-box">
              <div className="gni-kv-label">口径约束与数据局限</div>
              <ul className="event-list" style={{ margin: 0 }}>
                {(data.report_package?.limitations || []).map((lim, i) => (
                  <li key={`pl-${i}`} className="muted small">
                    {lim}
                  </li>
                ))}
                {(s.quality?.notes || []).slice(0, 4).map((note, i) => (
                  <li key={`qn-${i}`} className="muted small">
                    {note}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </details>
      </section>

    </div>
  )
}

function fmtPct(v: number | null | undefined) {
  return typeof v === 'number' ? `${(v * 100).toFixed(1)}%` : '—'
}

function V1StatsBlock({ v1 }: { v1: V1StatsByScope }) {
  const [dim, setDim] = useState<'board' | 'country' | 'topic'>('board')
  const g = v1.global
  if (!g) return null
  const boards = (v1.boards || []).filter((b) => b.article_count > 0)
  const countries = v1.countries || []
  const topics = (v1.topics || []).filter((t) => t.article_count > 0)

  const activeRows = dim === 'board' ? boards : dim === 'country' ? countries : topics
  const activeLabel =
    dim === 'board'
      ? '四大板块（板块间允许重叠）'
      : dim === 'country'
        ? '信源所属国家 (source_country)'
        : '15 个议题（允许跨议题重叠）'

  return (
    <div className="v1-stats-block" style={{ marginTop: 12, marginBottom: 16 }}>
      <div className="gni-table-head">
        <h3>V1.0 对华立场与议题统计（Article Count · published_at）</h3>
        <div className="gni-seg-group" role="group" aria-label="切换统计维度">
          <button
            type="button"
            className="gni-seg-btn"
            aria-pressed={dim === 'board'}
            onClick={() => setDim('board')}
          >
            四大板块
          </button>
          <button
            type="button"
            className="gni-seg-btn"
            aria-pressed={dim === 'country'}
            onClick={() => setDim('country')}
          >
            信源国家
          </button>
          <button
            type="button"
            className="gni-seg-btn"
            aria-pressed={dim === 'topic'}
            onClick={() => setDim('topic')}
          >
            15 议题
          </button>
        </div>
      </div>
      <p className="small">
        全球唯一涉华文章 <strong>{g.article_count}</strong> 篇 · 正面{' '}
        <strong>{fmtPct(g.positive_rate)}</strong> ({g.positive_count}) / 中性{' '}
        <strong>{fmtPct(g.neutral_rate)}</strong> ({g.neutral_count}) / 负面{' '}
        <strong>{fmtPct(g.negative_rate)}</strong> ({g.negative_count}) · Unclassified{' '}
        {g.unclassified_count} · 立场判定覆盖率 <strong>{fmtPct(g.stance_coverage_rate)}</strong>
      </p>
      <StanceMatrixTable rows={activeRows} dimensionLabel={activeLabel} />
    </div>
  )
}
