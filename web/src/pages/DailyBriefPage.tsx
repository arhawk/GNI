import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  analyzeReport,
  fetchDailyReport,
  fetchReportCalendar,
  type DailyReport,
  type ReportCalendarDay,
} from '../api'
import { DailyReportContent } from '../components/reports/DailyReportContent'
import { currentShanghaiMonth, shiftDay } from '../components/reports/reportAdapter'
import { ReportHeader } from '../components/reports/ReportHeader'
import { EmptyState, ErrorState, LoadingState } from '../components/StateBlocks'
import { ReportCalendarPopover } from './Reports'

export function DailyBriefPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlDate = searchParams.get('date') || undefined

  const [selectedDate, setSelectedDate] = useState<string>(urlDate || '')
  const [calendarMonth, setCalendarMonth] = useState<string>(
    (urlDate || currentShanghaiMonth()).slice(0, 7),
  )
  const [calendarDays, setCalendarDays] = useState<ReportCalendarDay[]>([])
  const [calendarOpen, setCalendarOpen] = useState(false)
  const [calendarView, setCalendarView] = useState<'day' | 'month'>('day')
  const calendarAnchorRef = useRef<HTMLDivElement | null>(null)

  const [data, setData] = useState<DailyReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [analyzing, setAnalyzing] = useState(false)
  const [analyzeError, setAnalyzeError] = useState<string | null>(null)

  useEffect(() => {
    fetchReportCalendar(calendarMonth)
      .then((res) => setCalendarDays(res.days || []))
      .catch(() => setCalendarDays([]))
  }, [calendarMonth])

  useEffect(() => {
    if (!calendarOpen) return
    const onDocClick = (e: MouseEvent) => {
      if (calendarAnchorRef.current && !calendarAnchorRef.current.contains(e.target as Node)) {
        setCalendarOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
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
    let cancelled = false
    const requestedDay = urlDate || undefined
    fetchDailyReport(requestedDay)
      .then((payload) => {
        if (cancelled) return
        setData(payload)
        setError(null)
        setLoading(false)
        if (payload?.period) {
          setSelectedDate(payload.period)
          const ym = payload.period.slice(0, 7)
          setCalendarMonth((prev) => (prev === ym ? prev : ym))
        }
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
  }, [urlDate])

  function selectDay(nextDay: string) {
    setLoading(true)
    setError(null)
    setAnalyzeError(null)
    setSelectedDate(nextDay)
    const ym = nextDay.slice(0, 7)
    if (ym !== calendarMonth) setCalendarMonth(ym)
    setSearchParams({ date: nextDay }, { replace: true })
    setCalendarOpen(false)
  }

  async function triggerAnalyze(opts: { force?: boolean; tasks?: string[] }) {
    const period = data?.period || selectedDate || undefined
    setAnalyzing(true)
    setAnalyzeError(null)
    try {
      const updated = await analyzeReport<DailyReport>('daily', {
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

  const activeDate = data?.period || selectedDate

  const dateControls = (
    <div className="report-date-anchor" ref={calendarAnchorRef}>
      {activeDate && (
        <button
          type="button"
          className="gni-btn-secondary"
          onClick={() => selectDay(shiftDay(activeDate, -1))}
          title="前一日"
        >
          ◀ 前一日
        </button>
      )}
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
        <span className="tabular-nums">{activeDate || '最近有数据日期'}</span>
        <span aria-hidden="true">{calendarOpen ? '▴' : '▾'}</span>
      </button>
      {activeDate && (
        <button
          type="button"
          className="gni-btn-secondary"
          onClick={() => selectDay(shiftDay(activeDate, 1))}
          title="后一日"
        >
          后一日 ▶
        </button>
      )}

      {calendarOpen && (
        <ReportCalendarPopover
          month={calendarMonth}
          days={calendarDays}
          selectedDate={activeDate}
          view={calendarView}
          onChangeView={setCalendarView}
          onChangeMonth={setCalendarMonth}
          onSelectDate={selectDay}
        />
      )}
    </div>
  )

  return (
    <div className="v2-report-page">
      <ReportHeader
        cadence="daily"
        eyebrow="DAILY INTELLIGENCE BRIEF · 每日情报简报"
        title="全球涉华舆论每日情报简报"
        period={data?.period || selectedDate}
        selectedDate={activeDate}
        generatedAt={data?.generated_at}
        coverageText={
          data
            ? `接入 ${data.connected?.countries ?? data.country_scope?.length ?? 0} 国 · 活跃信源 ${data.connected?.active_sources ?? '—'}`
            : undefined
        }
        windowSpec={data?.window_spec}
        qualityGate={data?.quality_gate}
        controls={dateControls}
      />

      {error && <ErrorState error={error} />}
      {!error && loading && <LoadingState label="加载 Daily Intelligence Brief…" />}
      {!error && !loading && !data && (
        <EmptyState
          title="暂无当日日报数据"
          detail="请选择日历中有报道记录的日期，或先执行采集与分析任务。"
        />
      )}
      {!error && !loading && data && (
        <DailyReportContent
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
