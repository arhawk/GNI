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
  if (tab === 'monthly') {
    return (
      <MonthlyPeriodBrief
        data={data}
        selectedDate={selectedDate}
        analyzing={analyzing}
        analyzeError={analyzeError}
        onGenerate={onGenerate}
        onRetryFailed={onRetryFailed}
      />
    )
  }
  return (
    <WeeklyPeriodBrief
      data={data}
      selectedDate={selectedDate}
      analyzing={analyzing}
      analyzeError={analyzeError}
      onGenerate={onGenerate}
      onRetryFailed={onRetryFailed}
    />
  )
}

type WeeklySections = {
  v1_stats?: V1StatsByScope
  v1_stats_prev?: V1StatsByScope
  historical_v1_stats?: Array<Record<string, unknown>>
  summary?: {
    overview_text?: string
    kpis?: Record<string, number>
    outlook?: string
  }
  major_events?: Array<Record<string, unknown>>
  event_evolution?: Array<Record<string, unknown>>
  cross_country_narrative?: unknown
  topic_share_change?: Array<{ topic: string; share_this_pct: number; share_last_pct: number; delta_pp: number }>
  source_concentration?: {
    total_articles: number
    unique_sources: number
    top1_share_pct: number
    top3_share_pct: number
    top_sources: Array<{ source_name: string; country_id: string | null; article_count: number; share_pct: number }>
  }
  new_countries?: string[]
  country_issue_matrix?: { note?: string; by_country?: Record<string, Record<string, number>> }
  sentiment_stance?: { note?: string }
  signals?: Array<Record<string, unknown>>
  quality?: { notes?: string[] }
}

const EVENT_STAGE_LABEL: Record<string, string> = {
  Emerging: '萌芽',
  Spreading: '扩散',
  Peak: '高峰',
  Sustained: '持续',
  Declining: '回落',
  Dormant: '沉寂',
  Unknown: '未判定',
}

function StageBadge({ stage }: { stage?: unknown }) {
  const key = typeof stage === 'string' && stage ? stage : 'Unknown'
  return (
    <span className="gni-pill" title={`事件阶段：${key}（确定性规则判定）`}>
      {EVENT_STAGE_LABEL[key] || key}
    </span>
  )
}

function WeeklyPeriodBrief({
  data,
  selectedDate,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  data: PeriodReport
  selectedDate: string
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
}) {
  const s = data.sections as WeeklySections
  const nar = data.narratives || {}
  const assessments = data.assessments || {}
  const assessmentsMeta = data.assessments_meta
  const pkgRefs = (data.report_package as { evidence_refs?: Array<Record<string, unknown>> } | undefined)?.evidence_refs
  const conc = s.source_concentration
  const narrativeAnalysis = assessments.narrative_analysis

  const matrixRows = Object.entries(s.country_issue_matrix?.by_country || {})
  const topicTotals = new Map<string, number>()
  for (const [, row] of matrixRows) {
    for (const [t, n] of Object.entries(row)) topicTotals.set(t, (topicTotals.get(t) || 0) + n)
  }
  const matrixTopics = [...topicTotals.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6)
    .map(([t]) => t)

  return (
    <article className="daily-brief">
      <header className="brief-hero">
        <ReportExportBar cadence="weekly" period={data.period} selectedDate={selectedDate} />
        <h1>每周变化分析 · Weekly Intelligence Report</h1>
        <WindowSpecBadge spec={data.window_spec} />
        <QualityGateBanner gate={data.quality_gate} />
        <p className="callout">{data.disclaimer}</p>
        {!assessments.overall_situation_assessment && <p>{s.summary?.overview_text || nar.executive}</p>}
      </header>

      <PeriodExecutiveOverview cadence="weekly" v1Global={s.v1_stats?.global} kpis={s.summary?.kpis || {}} />

      {/* Chapter 1 */}
      <section className="brief-section">
        <h2>1 · 周度综合研判（Weekly Executive Summary）</h2>
        <IntelligenceHeader
          assessments={assessments}
          assessmentsMeta={assessmentsMeta}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={onGenerate}
          onRetryFailed={onRetryFailed}
          title="周度核心变化与综合研判（本周 vs 上周）"
        />
        <CuratedEvidencePanel refs={pkgRefs as never} />
        {(s.historical_v1_stats || []).length > 0 && (
          <div style={{ marginTop: '0.75rem' }}>
            <h3>近 4 周文章级重算序列</h3>
            {data.visualizations?.trend_line && (
              <div style={{ marginBottom: '0.75rem' }}>
                <TrendLineChart data={data.visualizations.trend_line} />
              </div>
            )}
            <p className="muted small">近 4 周逐周 V1.0 文章级统计；缺失周如实标 0，不伪装成趋势。</p>
            <div className="gni-table-wrap">
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>周期</th>
                    <th className="gni-num">唯一文章数</th>
                    <th className="gni-num">正面 %</th>
                    <th className="gni-num">中性 %</th>
                    <th className="gni-num">负面 %</th>
                    <th className="gni-num">立场覆盖率</th>
                  </tr>
                </thead>
                <tbody>
                  {(s.historical_v1_stats || []).map((row, idx) => (
                    <tr key={String(row.label || idx)}>
                      <td className="gni-mono">{String(row.label || '—')}</td>
                      <td className="gni-num">
                        <strong>{String(row.article_count ?? 0)}</strong>
                      </td>
                      <td className="gni-num">{row.positive_pct != null ? `${row.positive_pct}%` : '—'}</td>
                      <td className="gni-num">{row.neutral_pct != null ? `${row.neutral_pct}%` : '—'}</td>
                      <td className="gni-num">{row.negative_pct != null ? `${row.negative_pct}%` : '—'}</td>
                      <td className="gni-num">{row.stance_coverage_pct != null ? `${row.stance_coverage_pct}%` : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Chapter 2 */}
      <section className="brief-section">
        <h2>2 · 本周重大事件回顾（Major Events Review）</h2>
        <EventInterpretationCards assessment={assessments.event_analysis} heading="本周重点事件解读" />
        {(s.major_events || []).length > 0 ? (
          <div className="gni-table-wrap" style={{ marginTop: '0.6rem' }}>
            <table className="gni-table">
              <thead>
                <tr>
                  <th>事件</th>
                  <th>当前阶段</th>
                  <th className="gni-num">本周篇数</th>
                  <th className="gni-num">覆盖国家</th>
                  <th className="gni-num">来源数</th>
                  <th>事件状态</th>
                </tr>
              </thead>
              <tbody>
                {(s.major_events || []).map((ev, idx) => {
                  const cov = (ev.coverage as { country_count?: number; source_count?: number } | undefined) || {}
                  return (
                    <tr key={String(ev.event_id || ev.id || idx)}>
                      <td>
                        {ev.href ? <Link to={String(ev.href)}>{String(ev.title || '—')}</Link> : String(ev.title || '—')}
                      </td>
                      <td>
                        <StageBadge stage={ev.analysis_stage} />
                      </td>
                      <td className="gni-num">
                        <strong>{String(ev.this_week_articles ?? 0)}</strong>
                      </td>
                      <td className="gni-num">{String(cov.country_count ?? '—')}</td>
                      <td className="gni-num">{String(cov.source_count ?? '—')}</td>
                      <td className="small muted">{String(ev.status || '—')}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted small">窗口内无事件卡。</p>
        )}
      </section>

      {/* Chapter 3 */}
      <section className="brief-section">
        <h2>3 · 事件演化（Event Evolution）</h2>
        <p className="muted small">
          事件本体阶段、报道关注变化与国别跟进分列呈现；阶段由文章级计数与首次出现时间的确定性规则判定。
        </p>
        {(s.event_evolution || []).length > 0 ? (
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>事件</th>
                  <th>事件阶段</th>
                  <th className="gni-num">本周报道</th>
                  <th className="gni-num">上周报道</th>
                  <th className="gni-num">新增国家</th>
                  <th>国别跟进</th>
                </tr>
              </thead>
              <tbody>
                {(s.event_evolution || []).map((ev, idx) => (
                  <tr key={String(ev.event_id || idx)}>
                    <td>
                      <Link to={`/events/${String(ev.event_id || '')}`}>{String(ev.title || '—')}</Link>
                    </td>
                    <td>
                      <StageBadge stage={ev.analysis_stage} />
                    </td>
                    <td className="gni-num">
                      <strong>{String(ev.this_week_articles ?? 0)}</strong>
                    </td>
                    <td className="gni-num muted">{String(ev.prev_week_articles ?? 0)}</td>
                    <td className="gni-num">{String(ev.new_country_count ?? 0)}</td>
                    <td className="small">
                      {Array.isArray(ev.countries) && ev.countries.length > 0 ? ev.countries.join(', ') : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted small">本周无可演化的重点事件。</p>
        )}
      </section>

      {/* Chapter 4 */}
      <section className="brief-section">
        <h2>4 · 跨国叙事横向比较（Cross-country Narrative Comparison）</h2>
        <CrossCountryAnalysisBlock
          assessment={assessments.country_comparison}
          title="同事件 / 同议题跨国叙事比较"
          dataSlot={
            Array.isArray(s.cross_country_narrative) && s.cross_country_narrative.length > 0 ? (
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

      {/* Chapter 5 */}
      <section className="brief-section">
        <h2>5 · 议题趋势变化解释（Topic Trends）</h2>
        <TopicTrendAnalysisBlock
          assessment={assessments.topic_analysis}
          title="本周 vs 上周议题变化原因解释"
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
        {(s.topic_share_change || []).length > 0 && (
          <div style={{ marginTop: '0.75rem' }}>
            <h3>议题占比变化（百分点）</h3>
            <p className="muted small">按主议题（primary）口径计算占比，变化按绝对值排序；占比变化不等于态度变化。</p>
            <div className="gni-table-wrap">
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>议题</th>
                    <th className="gni-num">上周占比</th>
                    <th className="gni-num">本周占比</th>
                    <th className="gni-num">变化（pp）</th>
                  </tr>
                </thead>
                <tbody>
                  {(s.topic_share_change || []).map((row) => (
                    <tr key={row.topic}>
                      <td className="small">{row.topic}</td>
                      <td className="gni-num muted">{row.share_last_pct}%</td>
                      <td className="gni-num">{row.share_this_pct}%</td>
                      <td className="gni-num">
                        <strong>{row.delta_pp > 0 ? `+${row.delta_pp}` : String(row.delta_pp)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {matrixTopics.length > 0 && (
          <div style={{ marginTop: '0.75rem' }}>
            <h3>国家 × 议题矩阵（本周）</h3>
            <p className="muted small">{s.country_issue_matrix?.note}</p>
            <div className="gni-table-wrap">
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>国家</th>
                    {matrixTopics.map((t) => (
                      <th key={t} className="gni-num small">
                        {t}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {matrixRows.map(([cid, row]) => (
                    <tr key={cid}>
                      <td>
                        <strong>{cid}</strong>
                      </td>
                      {matrixTopics.map((t) => (
                        <td key={t} className="gni-num">
                          {row[t] ? row[t] : '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Chapter 6 */}
      <section className="brief-section">
        <h2>6 · 情感与对华立场变化（Sentiment & Stance Changes）</h2>
        {data.visualizations?.stance_stacked && (
          <div style={{ marginBottom: '0.75rem' }}>
            <StanceStackedBar data={data.visualizations.stance_stacked} />
          </div>
        )}
        <StanceAnalysisBlock
          assessment={assessments.sentiment_stance_analysis}
          title="周度对华立场比例 vs 绝对数量变化解读"
          dataSlot={s.v1_stats ? <V1StatsBlock v1={s.v1_stats} /> : undefined}
        />
        <p className="muted small">{s.sentiment_stance?.note}</p>
      </section>

      {/* Chapter 7 */}
      <section className="brief-section">
        <h2>7 · 新兴风险与下周监测重点（Emerging Risks & Signals）</h2>
        <OutlookSignalsPanel
          assessment={assessments.risk_signal_assessment || assessments.outlook_assessment}
          heading="持续性异常、跨国扩散信号与下周监测清单"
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

      {/* Chapter 8 */}
      <section className="brief-section">
        <h2>8 · 数据覆盖与方法说明（Data Coverage & Methodology）</h2>
        {conc && conc.total_articles > 0 ? (
          <>
            <div className="gni-two-col">
              <div className="gni-kv-box">
                <div className="gni-kv-label">来源集中度</div>
                <div className="small">
                  Top1 占比 {conc.top1_share_pct}% · Top3 占比 {conc.top3_share_pct}% · 活跃来源 {conc.unique_sources} 个
                </div>
              </div>
              <div className="gni-kv-box">
                <div className="gni-kv-label">本周新进入国家</div>
                <div className="small">
                  {(s.new_countries || []).length > 0 ? (s.new_countries || []).join(', ') : '本周无新进入国家'}
                </div>
              </div>
            </div>
            <div className="gni-table-wrap" style={{ marginTop: '0.6rem' }}>
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>来源</th>
                    <th>所属国家</th>
                    <th className="gni-num">篇数</th>
                    <th className="gni-num">占比</th>
                  </tr>
                </thead>
                <tbody>
                  {conc.top_sources.map((src) => (
                    <tr key={`${src.source_name}-${src.country_id ?? ''}`}>
                      <td>{src.source_name}</td>
                      <td className="small">{src.country_id || '—'}</td>
                      <td className="gni-num">{src.article_count}</td>
                      <td className="gni-num">{src.share_pct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="muted small">本周无可统计的涉华文章，来源集中度不适用。</p>
        )}
        <ul className="event-list" style={{ marginTop: '0.6rem' }}>
          {(s.quality?.notes || []).map((note, i) => (
            <li key={i} className="small muted">
              {note}
            </li>
          ))}
        </ul>
        <p className="muted small">{data.disclaimer}</p>
      </section>

      {/* Chapter 9 */}
      <section className="brief-section">
        <h2>9 · 研究关联与含义（Research Implications）</h2>
        {narrativeAnalysis && (narrativeAnalysis.key_findings || []).length > 0 ? (
          <>
            <FindingsGrid findings={narrativeAnalysis.key_findings} />
            {(narrativeAnalysis.limitations || []).length > 0 && (
              <ul className="event-list" style={{ marginTop: '0.6rem' }}>
                {(narrativeAnalysis.limitations || []).map((lim, i) => (
                  <li key={i} className="small muted">
                    局限：{lim}
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : (
          <p className="muted small">
            尚未生成叙事研判（narrative_analysis）。生成后此处展示研究关联、传导机制、置信依据与反证限制。
          </p>
        )}
      </section>
    </article>
  )
}

type JudgmentRow = {
  judgment_id: string
  issued_period?: string
  verified_period?: string | null
  claim: string
  signal_state?: string | null
  subject?: string | null
  expected_direction?: string | null
  baseline_value?: number | null
  status: string
  verdict_note?: string | null
  error_reason?: string | null
}

type JudgmentReview = {
  note?: string
  verified_in_period?: JudgmentRow[]
  issued_in_period?: JudgmentRow[]
  verified_counts?: Record<string, number>
  pending_count?: number
}

type MonthlySections = {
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
  summary?: { overview_text?: string; kpis?: Record<string, number | null>; outlook?: string }
  major_events?: Array<Record<string, unknown>>
  topic_trends?: Array<Record<string, unknown>>
  topic_share_change?: Array<{ topic: string; share_this_pct: number; share_last_pct: number; delta_pp: number }>
  source_concentration?: WeeklySections['source_concentration']
  new_countries?: string[]
  sentiment_stance?: { note?: string }
  signals?: Array<Record<string, unknown>>
  quality?: { notes?: string[]; months_with_history?: number; missing_months?: string[] }
  judgment_review?: JudgmentReview
}

const JUDGMENT_STATUS_LABEL: Record<string, string> = {
  pending: '待核验',
  supported: '已支持',
  revised: '已修正',
  refuted: '已证伪',
  unverifiable: '不可核验',
}

function JudgmentStatusPill({ status }: { status: string }) {
  const cls = status === 'supported' ? 'ok' : status === 'refuted' ? 'err' : status === 'revised' ? 'warn' : ''
  return <span className={`gni-task-pill ${cls}`}>{JUDGMENT_STATUS_LABEL[status] || status}</span>
}

function JudgmentReviewTable({ rows, emptyText }: { rows: JudgmentRow[]; emptyText: string }) {
  if (rows.length === 0) return <p className="muted small">{emptyText}</p>
  return (
    <div className="gni-table-wrap">
      <table className="gni-table">
        <thead>
          <tr>
            <th>判断</th>
            <th>信号状态</th>
            <th>主体</th>
            <th>核验结果</th>
            <th>依据与误差原因</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.issued_period}-${r.judgment_id}`}>
              <td className="small">
                {r.claim}
                <div className="muted small">
                  issued {r.issued_period || '—'}
                  {r.verified_period ? ` · verified ${r.verified_period}` : ''}
                </div>
              </td>
              <td className="small">{r.signal_state || '—'}</td>
              <td className="small">{r.subject || '—'}</td>
              <td>
                <JudgmentStatusPill status={r.status} />
              </td>
              <td className="small">
                {r.verdict_note || '—'}
                {r.error_reason && <div className="muted small">原因：{r.error_reason}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function MonthlyPeriodBrief({
  data,
  selectedDate,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  data: PeriodReport
  selectedDate: string
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (tasks: string[]) => void
}) {
  const s = data.sections as MonthlySections
  const nar = data.narratives || {}
  const assessments = data.assessments || {}
  const assessmentsMeta = data.assessments_meta
  const pkgRefs = (data.report_package as { evidence_refs?: Array<Record<string, unknown>> } | undefined)?.evidence_refs
  const conc = s.source_concentration
  const kpis = (s.summary?.kpis || {}) as Record<string, number>
  const review = s.judgment_review
  const momGrowth = s.summary?.kpis?.mom_growth_pct

  return (
    <article className="daily-brief">
      <header className="brief-hero">
        <ReportExportBar cadence="monthly" period={data.period} selectedDate={selectedDate} />
        <h1>每月战略研判 · Monthly Strategic Review</h1>
        <WindowSpecBadge spec={data.window_spec} />
        <QualityGateBanner gate={data.quality_gate} />
        <p className="callout">{data.disclaimer}</p>
        {!assessments.overall_situation_assessment && <p>{s.summary?.overview_text || nar.executive}</p>}
      </header>

      <PeriodExecutiveOverview cadence="monthly" v1Global={s.v1_stats?.global} kpis={kpis} />

      {/* Chapter 1 */}
      <section className="brief-section">
        <h2>1 · 月度战略总评（Monthly Executive Assessment）</h2>
        <IntelligenceHeader
          assessments={assessments}
          assessmentsMeta={assessmentsMeta}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={onGenerate}
          onRetryFailed={onRetryFailed}
          title="月度战略总评与核心发现"
        />
        <CuratedEvidencePanel refs={pkgRefs as never} />
      </section>

      {/* Chapter 2 */}
      <section className="brief-section">
        <h2>2 · 全球关注格局（Global Attention Landscape）</h2>
        {data.visualizations?.trend_line && (
          <div style={{ marginBottom: '0.75rem' }}>
            <TrendLineChart data={data.visualizations.trend_line} />
          </div>
        )}
        {(s.historical_v1_stats || []).length > 0 && (
          <div className="gni-table-wrap">
            <table className="gni-table">
              <thead>
                <tr>
                  <th>月份</th>
                  <th className="gni-num">唯一文章数</th>
                  <th className="gni-num">正面 %</th>
                  <th className="gni-num">中性 %</th>
                  <th className="gni-num">负面 %</th>
                  <th className="gni-num">立场覆盖率</th>
                </tr>
              </thead>
              <tbody>
                {(s.historical_v1_stats || []).map((row, idx) => (
                  <tr key={String(row.month || idx)}>
                    <td className="gni-mono">
                      {String(row.month || '—')}
                      {row.is_partial ? <span className="muted small"> · 未完整</span> : null}
                    </td>
                    <td className="gni-num">
                      <strong>{String(row.article_count ?? 0)}</strong>
                    </td>
                    <td className="gni-num">{row.positive_pct != null ? `${row.positive_pct}%` : '—'}</td>
                    <td className="gni-num">{row.neutral_pct != null ? `${row.neutral_pct}%` : '—'}</td>
                    <td className="gni-num">{row.negative_pct != null ? `${row.negative_pct}%` : '—'}</td>
                    <td className="gni-num">{row.stance_coverage_pct != null ? `${row.stance_coverage_pct}%` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted small">
          所有月度统计均直接基于文章级 V1.0 口径重算（不合并周报）；缺失月份如实标 0，不伪装成趋势。
          {momGrowth != null ? ` 本月环比 ${momGrowth > 0 ? '+' : ''}${momGrowth}%。` : ' 本月环比不适用（上月无样本）。'}
        </p>
        {conc && conc.total_articles > 0 && (
          <div className="gni-two-col" style={{ marginTop: '0.6rem' }}>
            <div className="gni-kv-box">
              <div className="gni-kv-label">来源集中度</div>
              <div className="small">
                Top1 占比 {conc.top1_share_pct}% · Top3 占比 {conc.top3_share_pct}% · 活跃来源 {conc.unique_sources} 个
              </div>
            </div>
            <div className="gni-kv-box">
              <div className="gni-kv-label">本月新进入国家</div>
              <div className="small">
                {(s.new_countries || []).length > 0 ? (s.new_countries || []).join(', ') : '本月无新进入国家'}
              </div>
            </div>
          </div>
        )}
        {(s.topic_share_change || []).length > 0 && (
          <div style={{ marginTop: '0.75rem' }}>
            <h3>议题占比变化（百分点）</h3>
            <p className="muted small">按主议题（primary）口径计算占比；占比变化不等于态度变化。</p>
            <div className="gni-table-wrap">
              <table className="gni-table">
                <thead>
                  <tr>
                    <th>议题</th>
                    <th className="gni-num">上月占比</th>
                    <th className="gni-num">本月占比</th>
                    <th className="gni-num">变化（pp）</th>
                  </tr>
                </thead>
                <tbody>
                  {(s.topic_share_change || []).slice(0, 12).map((row) => (
                    <tr key={row.topic}>
                      <td className="small">{row.topic}</td>
                      <td className="gni-num muted">{row.share_last_pct}%</td>
                      <td className="gni-num">{row.share_this_pct}%</td>
                      <td className="gni-num">
                        <strong>{row.delta_pp > 0 ? `+${row.delta_pp}` : String(row.delta_pp)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <div style={{ marginTop: '0.75rem' }}>
          <TopicTrendAnalysisBlock
            assessment={assessments.topic_analysis}
            title="长期议题结构变化与持续性分析"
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
        </div>
        {assessments.change_detection_assessment && (
          <div style={{ marginTop: '0.75rem' }}>
            <FindingsGrid findings={assessments.change_detection_assessment.key_findings} />
          </div>
        )}
      </section>

      {/* Chapter 3 */}
      <section className="brief-section">
        <h2>3 · 重大事件回顾（Major Event Retrospective）</h2>
        <EventInterpretationCards assessment={assessments.event_analysis} heading="月度重大事件阶段性回顾" />
        {(s.major_events || []).length > 0 ? (
          <div className="gni-table-wrap" style={{ marginTop: '0.6rem' }}>
            <table className="gni-table">
              <thead>
                <tr>
                  <th>事件</th>
                  <th className="gni-num">本月篇数</th>
                  <th className="gni-num">覆盖国家</th>
                  <th className="gni-num">来源数</th>
                  <th>事件状态</th>
                </tr>
              </thead>
              <tbody>
                {(s.major_events || []).map((ev, idx) => {
                  const cov = (ev.coverage as { country_count?: number; source_count?: number } | undefined) || {}
                  return (
                    <tr key={String(ev.event_id || ev.id || idx)}>
                      <td>
                        {ev.href ? <Link to={String(ev.href)}>{String(ev.title || '—')}</Link> : String(ev.title || '—')}
                      </td>
                      <td className="gni-num">
                        <strong>{String(ev.this_month_articles ?? 0)}</strong>
                      </td>
                      <td className="gni-num">{String(cov.country_count ?? '—')}</td>
                      <td className="gni-num">{String(cov.source_count ?? '—')}</td>
                      <td className="small muted">{String(ev.status || '—')}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted small">窗口内无事件卡。</p>
        )}
      </section>

      {/* Chapter 4 */}
      <section className="brief-section">
        <h2>4 · 国别媒体画像（Country-Level Analysis）</h2>
        <CrossCountryAnalysisBlock
          assessment={assessments.country_comparison}
          title="国别监测媒体画像（非政府立场）"
          dataSlot={
            (s.country_profiles || []).length > 0 ? (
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
            ) : undefined
          }
        />
      </section>

      {/* Chapter 5 */}
      <section className="brief-section">
        <h2>5 · 叙事格局（Narrative Landscape）</h2>
        {assessments.narrative_analysis && (assessments.narrative_analysis.key_findings || []).length > 0 && (
          <FindingsGrid findings={assessments.narrative_analysis.key_findings} />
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
        <p className="muted small">{s.narrative_landscape?.note}</p>
      </section>

      {/* Chapter 6 */}
      <section className="brief-section">
        <h2>6 · 长期对华立场趋势（Sentiment & Stance Long-term Trends）</h2>
        {data.visualizations?.stance_stacked && (
          <div style={{ marginBottom: '0.75rem' }}>
            <StanceStackedBar data={data.visualizations.stance_stacked} />
          </div>
        )}
        <StanceAnalysisBlock
          assessment={assessments.sentiment_stance_analysis}
          title="长期对华立场演变与单事件冲击辨析"
          dataSlot={s.v1_stats ? <V1StatsBlock v1={s.v1_stats} /> : undefined}
        />
        <p className="muted small">{s.sentiment_stance?.note}</p>
      </section>

      {/* Chapter 7 */}
      <section className="brief-section">
        <h2>7 · 战略风险信号（Emerging Risks & Strategic Signals）</h2>
        <OutlookSignalsPanel
          assessment={assessments.risk_signal_assessment}
          heading="战略风险信号：持续性关注、叙事强化、跨国扩散与议题迁移"
        />
        <details style={{ marginTop: '0.5rem' }}>
          <summary className="muted small">查看规则引擎原始信号（{(s.signals || []).length}）</summary>
          <ul className="event-list">
            {(s.signals || []).slice(0, 8).map((sig) => (
              <li key={String(sig.id)}>
                <strong>{String(sig.title)}</strong>
                <div className="muted small">{String(sig.summary || '')}</div>
              </li>
            ))}
          </ul>
        </details>
      </section>

      {/* Chapter 8 */}
      <section className="brief-section">
        <h2>8 · 展望（Outlook）</h2>
        <OutlookSignalsPanel
          assessment={assessments.outlook_assessment}
          heading="下月条件性展望：观察对象、触发条件、失效条件与不确定性（非预测必然）"
        />
        {!assessments.outlook_assessment && (
          <>
            <p>{nar.outlook || '尚未生成条件性展望。'}</p>
            {s.summary?.outlook && <p className="callout">{s.summary.outlook}</p>}
          </>
        )}
        <h3 style={{ marginTop: '1rem' }}>上期判断回顾（历史判断验证）</h3>
        <p className="muted small">
          {review?.note ||
            '上期判断的核验仅使用文章级确定性计数，LLM 不参与裁决。'}
        </p>
        {review && (
          <p className="small">
            本期核验结果：
            {Object.entries(review.verified_counts || {})
              .map(([k, v]) => `${JUDGMENT_STATUS_LABEL[k] || k} ${v}`)
              .join(' · ')}
            {typeof review.pending_count === 'number' ? ` · 本期待核验 ${review.pending_count}` : ''}
          </p>
        )}
        <JudgmentReviewTable
          rows={review?.verified_in_period || []}
          emptyText="本期没有需要核验的上期判断（上期无可记录判断，或尚未运行分析）。"
        />
        {(review?.issued_in_period || []).length > 0 && (
          <details style={{ marginTop: '0.5rem' }}>
            <summary className="muted small">本期发布的可核验判断（{(review?.issued_in_period || []).length}），下期将据此核验</summary>
            <JudgmentReviewTable rows={review?.issued_in_period || []} emptyText="" />
          </details>
        )}
      </section>

      {/* Chapter 9 */}
      <section className="brief-section">
        <h2>9 · 数据覆盖与方法说明（Data Coverage & Methodology）</h2>
        <p className="small">
          历史窗口有数据的月份：{s.quality?.months_with_history ?? '—'}
          {(s.quality?.missing_months || []).length > 0
            ? `；缺失月份：${(s.quality?.missing_months || []).join(', ')}（缺失月份不伪装成趋势）`
            : ''}
        </p>
        <ul className="event-list" style={{ marginTop: '0.6rem' }}>
          {(s.quality?.notes || []).map((note, i) => (
            <li key={i} className="small muted">
              {note}
            </li>
          ))}
        </ul>
        <p className="muted small">{data.disclaimer}</p>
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
