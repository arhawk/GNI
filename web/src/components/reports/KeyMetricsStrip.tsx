import type { MetricItemVM } from './reportAdapter'

export function KeyMetricsStrip({ items }: { items: MetricItemVM[] }) {
  if (!items.length) return null
  return (
    <div className="v2-metrics-strip" role="region" aria-label="关键统计指标">
      {items.map((item) => (
        <div key={item.label} className="v2-metric-cell">
          <span className="v2-metric-label">{item.label}</span>
          <span className="v2-metric-value">{item.value}</span>
          {item.sub && <span className="v2-metric-sub">{item.sub}</span>}
        </div>
      ))}
    </div>
  )
}
