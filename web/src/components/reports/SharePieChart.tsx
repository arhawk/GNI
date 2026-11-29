type SliceInput = {
  label: string
  value: number
}

const PALETTE = [
  '#2563eb', // blue
  '#16a34a', // emerald
  '#d97706', // amber
  '#7c3aed', // violet
  '#dc2626', // red
  '#0891b2', // cyan
  '#db2777', // pink
  '#64748b', // slate (for "其他")
]

function polarToCartesian(cx: number, cy: number, r: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
}

function arcPath(cx: number, cy: number, r: number, startAngle: number, endAngle: number): string {
  const span = endAngle - startAngle
  if (span >= 359.99) {
    // Full circle split into two halves so SVG arc renders cleanly
    const p1 = polarToCartesian(cx, cy, r, 0)
    const p2 = polarToCartesian(cx, cy, r, 180)
    return `M ${p1.x} ${p1.y} A ${r} ${r} 0 1 1 ${p2.x} ${p2.y} A ${r} ${r} 0 1 1 ${p1.x} ${p1.y}`
  }
  const start = polarToCartesian(cx, cy, r, endAngle)
  const end = polarToCartesian(cx, cy, r, startAngle)
  const largeArc = span > 180 ? 1 : 0
  return `M ${cx} ${cy} L ${start.x} ${start.y} A ${r} ${r} 0 ${largeArc} 0 ${end.x} ${end.y} Z`
}

export function SharePieChart({
  title,
  items,
  maxSlices = 6,
}: {
  title: string
  items: SliceInput[]
  maxSlices?: number
}) {
  const sorted = [...items].filter((i) => i.value > 0).sort((a, b) => b.value - a.value)
  const total = sorted.reduce((acc, cur) => acc + cur.value, 0)

  const grouped: SliceInput[] =
    sorted.length > maxSlices
      ? [
          ...sorted.slice(0, maxSlices),
          {
            label: '其他',
            value: sorted.slice(maxSlices).reduce((acc, cur) => acc + cur.value, 0),
          },
        ]
      : sorted

  let angle = 0
  const slices = grouped.map((item, idx) => {
    const pct = total > 0 ? (item.value / total) * 100 : 0
    const sweep = total > 0 ? (item.value / total) * 360 : 0
    const startAngle = angle
    const endAngle = angle + sweep
    angle = endAngle
    return {
      ...item,
      pct,
      startAngle,
      endAngle,
      color: PALETTE[idx % PALETTE.length],
    }
  })

  return (
    <div className="v2-finding-card" style={{ padding: '14px 16px' }}>
      <div style={{ fontSize: '0.86rem', fontWeight: 600, color: '#0f172a', marginBottom: '10px' }}>
        {title}
      </div>
      {total === 0 ? (
        <p className="muted small" style={{ margin: 0 }}>
          暂无数据
        </p>
      ) : (
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px', flexWrap: 'wrap' }}>
          <svg
            viewBox="0 0 120 120"
            width="112"
            height="112"
            style={{ flexShrink: 0 }}
            role="img"
            aria-label={title}
          >
            {slices.map((s) => (
              <path key={s.label} d={arcPath(60, 60, 52, s.startAngle, s.endAngle)} fill={s.color}>
                <title>{`${s.label}: ${s.value} 篇 (${s.pct.toFixed(1)}%)`}</title>
              </path>
            ))}
            <circle cx="60" cy="60" r="28" fill="#ffffff" />
            <text
              x="60"
              y="57"
              textAnchor="middle"
              fontSize="13"
              fontWeight="700"
              fill="#0f172a"
            >
              {total}
            </text>
            <text x="60" y="70" textAnchor="middle" fontSize="9" fill="#64748b">
              篇次
            </text>
          </svg>

          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: '4px',
              flex: '1 1 110px',
              minWidth: 0,
              fontSize: '0.76rem',
            }}
          >
            {slices.map((s) => (
              <div
                key={s.label}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '6px',
                }}
              >
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    minWidth: 0,
                    overflow: 'hidden',
                  }}
                >
                  <span
                    style={{
                      width: '8px',
                      height: '8px',
                      borderRadius: '2px',
                      background: s.color,
                      flexShrink: 0,
                    }}
                  />
                  <span
                    style={{
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                      color: '#334155',
                    }}
                    title={s.label}
                  >
                    {s.label}
                  </span>
                </span>
                <span className="tabular-nums muted" style={{ flexShrink: 0 }}>
                  {s.value} · {s.pct.toFixed(1)}%
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
