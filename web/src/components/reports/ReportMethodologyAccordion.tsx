export function ReportMethodologyAccordion({
  methodologyVersion,
  taxonomyVersion,
  disclaimer,
  limitations = [],
  qualityNotes = [],
  extraDetails,
}: {
  methodologyVersion?: string
  taxonomyVersion?: string
  disclaimer?: string
  limitations?: string[]
  qualityNotes?: string[]
  extraDetails?: Array<{ label: string; value: string }>
}) {
  const allNotes = Array.from(new Set([...limitations, ...qualityNotes].filter(Boolean)))

  return (
    <details className="v2-accordion">
      <summary>
        <span>Methodology &amp; Limitations · 统计口径、样本边界与数据质量</span>
        <span className="muted small">
          {methodologyVersion || 'methodology_v1.0'} · {taxonomyVersion || 'taxonomy_v1.0'} ▾
        </span>
      </summary>
      <div className="v2-accordion-body">
        {disclaimer && <p style={{ margin: 0 }}>{disclaimer}</p>}

        {extraDetails && extraDetails.length > 0 && (
          <div className="v2-meta-row">
            {extraDetails.map((d) => (
              <span key={d.label}>
                <strong>{d.label}：</strong>
                {d.value}
              </span>
            ))}
          </div>
        )}

        <div>
          <strong>固定统计口径（STATISTICAL_METHODOLOGY_V1.md）</strong>
          <ul style={{ margin: '6px 0 0', paddingLeft: '18px' }}>
            <li>核心数量指标为唯一去重文章数（Article Count），按 published_at 归入时间窗口。</li>
            <li>多议题/多板块允许重叠；单个议题/板块内去重，议题数相加不等于全球去重总量。</li>
            <li>对华立场（target = china_mainland）仅统计媒体自身声音；引述对象（quoted_actor）另行保存，不继承为媒体立场。</li>
            <li>Unclassified 保留在总文章数中，但不进入 Positive / Neutral / Negative 比例分母，并同步披露 Stance Coverage Rate。</li>
            <li>国家归属严格按信源所属国家（source_country），不代表政府官方立场或全民舆论。</li>
            <li>事件时间（event_time）未知时保持 NULL，展示代理时间均明确标注 Publication Proxy。</li>
          </ul>
        </div>

        {allNotes.length > 0 && (
          <div>
            <strong>本期数据局限与质量说明</strong>
            <ul style={{ margin: '6px 0 0', paddingLeft: '18px' }}>
              {allNotes.map((note, idx) => (
                <li key={idx}>{note}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  )
}
