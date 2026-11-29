import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  analyzeReport,
  fetchMonthlyReport,
  fetchWeeklyReport,
  type PeriodReport,
} from '../api'
import { MonthlyReportContent } from '../components/reports/MonthlyReportContent'
import {
  currentShanghaiMonth,
  shiftDay,
  shiftMonth,
  todayShanghaiDate,
} from '../components/reports/reportAdapter'
import { ReportHeader } from '../components/reports/ReportHeader'
import { WeeklyReportContent } from '../components/reports/WeeklyReportContent'
import { EmptyState, ErrorState, LoadingState } from '../components/StateBlocks'

type ResearchTab = 'weekly' | 'monthly'
type MonthlyMode = 'calendar_month' | 'rolling_30d'

export function PeriodicResearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTab: ResearchTab = searchParams.get('tab') === 'monthly' ? 'monthly' : 'weekly'

  const [tab, setTab] = useState<ResearchTab>(initialTab)
  const [weekEnd, setWeekEnd] = useState<string>(searchParams.get('end') || todayShanghaiDate())
  const [selectedMonth, setSelectedMonth] = useState<string>(
    searchParams.get('month') || currentShanghaiMonth(),
  )
  const [monthlyMode, setMonthlyMode] = useState<MonthlyMode>(
    searchParams.get('mode') === 'rolling_30d' ? 'rolling_30d' : 'calendar_month',
  )
  const [rollingEnd, setRollingEnd] = useState<string>(
    searchParams.get('end') || todayShanghaiDate(),
  )

  const [data, setData] = useState<PeriodReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analyzeError, setAnalyzeError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const loader =
      tab === 'weekly'
        ? fetchWeeklyReport(weekEnd)
        : monthlyMode === 'rolling_30d'
          ? fetchMonthlyReport({ end: rollingEnd })
          : fetchMonthlyReport({ month: selectedMonth })

    loader
      .then((payload) => {
        if (cancelled) return
        setData(payload)
        setError(null)
        setLoading(false)
      })
      .catch((e: Error) => {
        if (cancelled) return
        setError(e.message)
        setData(null)
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [tab, weekEnd, selectedMonth, monthlyMode, rollingEnd])

  function switchTab(nextTab: ResearchTab) {
    setLoading(true)
    setError(null)
    setAnalyzeError(null)
    setTab(nextTab)
    const nextParams = new URLSearchParams(searchParams)
    nextParams.set('tab', nextTab)
    setSearchParams(nextParams, { replace: true })
  }

  function changeWeekEnd(nextEnd: string) {
    setLoading(true)
    setError(null)
    setWeekEnd(nextEnd)
  }

  function changeMonth(nextMonth: string) {
    setLoading(true)
    setError(null)
    setSelectedMonth(nextMonth)
  }

  function toggleMonthlyMode(nextMode: MonthlyMode) {
    setLoading(true)
    setError(null)
    setMonthlyMode(nextMode)
  }

  async function triggerAnalyze(opts: { force?: boolean; tasks?: string[] }) {
    setAnalyzing(true)
    setAnalyzeError(null)
    try {
      const period =
        tab === 'weekly'
          ? weekEnd
          : monthlyMode === 'rolling_30d'
            ? rollingEnd
            : selectedMonth
      const updated = await analyzeReport<PeriodReport>(tab, {
        period,
        force: opts.force,
        tasks: opts.tasks,
      })
      setData(updated)
    } catch (e) {
      setAnalyzeError(e instanceof Error ? e.message : String(e))
    } finally {
      setAnalyzing(false)
    }
  }

  const controls = (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px' }}>
      <div className="v2-tabs" role="tablist" aria-label="周期报告类型">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'weekly'}
          className={`v2-tab${tab === 'weekly' ? ' active' : ''}`}
          onClick={() => switchTab('weekly')}
        >
          Weekly Research
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'monthly'}
          className={`v2-tab${tab === 'monthly' ? ' active' : ''}`}
          onClick={() => switchTab('monthly')}
        >
          Monthly Strategic Review
        </button>
      </div>

      {tab === 'weekly' ? (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
          <button
            type="button"
            className="gni-btn-secondary"
            onClick={() => changeWeekEnd(shiftDay(weekEnd, -7))}
          >
            ◀ 上一周
          </button>
          <input
            type="date"
            value={weekEnd}
            onChange={(e) => e.target.value && changeWeekEnd(e.target.value)}
            aria-label="周报截止日期"
            className="report-date-trigger"
          />
          <button
            type="button"
            className="gni-btn-secondary"
            onClick={() => changeWeekEnd(shiftDay(weekEnd, 7))}
          >
            下一周 ▶
          </button>
        </div>
      ) : (
        <div style={{ display: 'inline-flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' }}>
          {monthlyMode === 'calendar_month' ? (
            <>
              <button
                type="button"
                className="gni-btn-secondary"
                onClick={() => changeMonth(shiftMonth(selectedMonth, -1))}
              >
                ◀ 上月
              </button>
              <input
                type="month"
                value={selectedMonth}
                onChange={(e) => e.target.value && changeMonth(e.target.value)}
                aria-label="选择自然月"
                className="report-date-trigger"
              />
              <button
                type="button"
                className="gni-btn-secondary"
                onClick={() => changeMonth(shiftMonth(selectedMonth, 1))}
              >
                下月 ▶
              </button>
              <button
                type="button"
                className="gni-btn-secondary"
                onClick={() => toggleMonthlyMode('rolling_30d')}
                title="切换为自定义滚动 30 天窗口"
              >
                切至滚动 30 天
              </button>
            </>
          ) : (
            <>
              <span className="v2-badge v2-badge-hypothesis">自定义滚动 30 天窗口</span>
              <input
                type="date"
                value={rollingEnd}
                onChange={(e) => {
                  if (e.target.value) {
                    setLoading(true)
                    setError(null)
                    setRollingEnd(e.target.value)
                  }
                }}
                aria-label="滚动30天截止日期"
                className="report-date-trigger"
              />
              <button
                type="button"
                className="gni-btn-secondary"
                onClick={() => toggleMonthlyMode('calendar_month')}
              >
                返回自然月（默认）
              </button>
            </>
          )}
        </div>
      )}
    </div>
  )

  return (
    <div className="v2-report-page">
      <ReportHeader
        cadence={tab}
        eyebrow={
          tab === 'weekly'
            ? 'WEEKLY RESEARCH · 周度研究报告'
            : 'MONTHLY STRATEGIC REVIEW · 月度战略复盘'
        }
        title={
          tab === 'weekly'
            ? '全球涉华舆论周度变化研究'
            : '全球涉华舆论月度战略评估'
        }
        period={data?.period || (tab === 'weekly' ? weekEnd : selectedMonth)}
        selectedDate={tab === 'weekly' ? weekEnd : rollingEnd}
        selectedMonth={selectedMonth}
        monthlyMode={monthlyMode}
        generatedAt={data?.generated_at}
        windowSpec={data?.window_spec}
        qualityGate={data?.quality_gate}
        controls={controls}
      />

      {error && <ErrorState error={error} />}
      {!error && loading && (
        <LoadingState label={`加载${tab === 'weekly' ? '周度研究报告' : '月度战略评估'}…`} />
      )}
      {!error && !loading && !data && (
        <EmptyState
          title="当前周期暂无报告数据"
          detail="请切换其他日期或自然月。"
        />
      )}
      {!error && !loading && data && tab === 'weekly' && (
        <WeeklyReportContent
          data={data}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={(force) => triggerAnalyze({ force })}
          onRetryFailed={(tasks) => triggerAnalyze({ tasks, force: true })}
        />
      )}
      {!error && !loading && data && tab === 'monthly' && (
        <MonthlyReportContent
          data={data}
          analyzing={analyzing}
          analyzeError={analyzeError}
          onGenerate={(force) => triggerAnalyze({ force })}
          onRetryFailed={(tasks) => triggerAnalyze({ tasks, force: true })}
        />
      )}
    </div>
  )
}
