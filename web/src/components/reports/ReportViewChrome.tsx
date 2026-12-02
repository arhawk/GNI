type CuratedRef = {
  article_id?: string
  title?: string
  source_name?: string
  country_code?: string
  china_stance?: string
  url?: string
  published_at?: string
}

export function ReportExportBar({
  cadence,
  period,
  selectedDate,
  selectedMonth,
  monthlyMode = 'calendar_month',
}: {
  cadence: 'daily' | 'weekly' | 'monthly'
  period?: string
  selectedDate?: string
  selectedMonth?: string
  monthlyMode?: 'calendar_month' | 'rolling_30d'
}) {
  const mdHref =
    cadence === 'daily'
      ? `/api/reports/daily/package?format=markdown${selectedDate ? `&date=${encodeURIComponent(selectedDate)}` : ''}`
      : cadence === 'weekly'
        ? `/api/reports/weekly/package?format=markdown${selectedDate ? `&end=${encodeURIComponent(selectedDate)}` : ''}`
        : monthlyMode === 'rolling_30d' && selectedDate
          ? `/api/reports/monthly/package?format=markdown&end=${encodeURIComponent(selectedDate)}`
          : `/api/reports/monthly/package?format=markdown${selectedMonth ? `&month=${encodeURIComponent(selectedMonth)}` : ''}`

  const handleExportPdf = () => {
    const prevTitle = document.title
    const suffix = period || selectedDate || selectedMonth || 'report'
    document.title = `GNI_${cadence}_${suffix}`
    window.print()
    window.setTimeout(() => {
      document.title = prevTitle
    }, 300)
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px', fontSize: '0.78rem' }}>
      <span className="muted">
        {cadence === 'daily'
          ? 'Daily Intelligence Brief · 3–5 分钟快速信号发现'
          : cadence === 'weekly'
            ? 'Weekly Research · 8–15 分钟变化归因与跨国比较'
            : 'Monthly Strategic Review · 15–25 分钟长期结构演变'}
        {period ? ` · 周期 ${period}` : ''}
      </span>
      <div className="v2-no-print" style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <a
          href={mdHref}
          target="_blank"
          rel="noreferrer"
          className="gni-btn-secondary"
          style={{ textDecoration: 'none' }}
        >
          导出 Markdown 简报
        </a>
        <button type="button" className="gni-btn-secondary" onClick={handleExportPdf}>
          导出 PDF
        </button>
      </div>
    </div>
  )
}

export function CuratedEvidencePanel({
  refs,
}: {
  refs?: CuratedRef[]
}) {
  const list = (refs ?? []).filter((r) => r && r.title).slice(0, 6)
  if (list.length === 0) return null
  return (
    <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
      <summary className="cursor-pointer font-semibold text-slate-700">
        精选代表证据（{list.length} 篇 · 多国/多源去重抽样）
      </summary>
      <ul className="mt-2.5 space-y-2">
        {list.map((r, idx) => (
          <li key={`${r.article_id ?? idx}`} className="rounded-lg border border-slate-200 bg-white p-2.5">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span className="font-medium text-slate-800">
                {r.url ? (
                  <a href={r.url} target="_blank" rel="noreferrer" className="hover:underline">
                    {r.title}
                  </a>
                ) : (
                  r.title
                )}
              </span>
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                {r.source_name || 'Unknown'}
                {r.country_code ? ` · ${r.country_code}` : ''}
                {r.china_stance ? ` · ${r.china_stance}` : ''}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </details>
  )
}
