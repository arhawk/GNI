import type { ReactNode } from 'react'
import type { ReportQualityGate, ReportWindowSpec } from '../../api'
import { fmtDateTime } from '../StateBlocks'
import { ReportExportBar } from './ReportViewChrome'
import { QualityGateBanner, WindowSpecBadge } from './ReportVisualizations'

export function ReportHeader({
  cadence,
  eyebrow,
  title,
  period,
  selectedDate,
  selectedMonth,
  monthlyMode,
  generatedAt,
  coverageText,
  windowSpec,
  qualityGate,
  controls,
}: {
  cadence: 'daily' | 'weekly' | 'monthly'
  eyebrow: string
  title: string
  period?: string
  selectedDate?: string
  selectedMonth?: string
  monthlyMode?: 'calendar_month' | 'rolling_30d'
  generatedAt?: string | null
  coverageText?: string
  windowSpec?: ReportWindowSpec | null
  qualityGate?: ReportQualityGate | null
  controls?: ReactNode
}) {
  return (
    <header className="v2-report-header">
      <ReportExportBar
        cadence={cadence}
        period={period}
        selectedDate={selectedDate}
        selectedMonth={selectedMonth}
        monthlyMode={monthlyMode}
      />

      <div className="v2-report-header-top">
        <div>
          <div className="v2-eyebrow">{eyebrow}</div>
          <h1 className="v2-report-title">{title}</h1>
        </div>
        {controls && <div className="v2-controls-bar">{controls}</div>}
      </div>

      <div className="v2-meta-row">
        {period && <span className="tabular-nums">报告周期：{period}</span>}
        {generatedAt && <span className="tabular-nums">更新时间：{fmtDateTime(generatedAt)}</span>}
        {coverageText && <span>{coverageText}</span>}
      </div>

      <WindowSpecBadge spec={windowSpec ?? undefined} />
      <QualityGateBanner gate={qualityGate ?? undefined} />
    </header>
  )
}
