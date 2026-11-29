import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { fetchEvidenceLookup, type EvidenceLookupPayload, type EvidenceSegment } from '../apiV2'
import type { EvidenceDrawerContext } from './EvidenceContext'
import { fmtDateTime, StanceBadge } from './StateBlocks'
import './intel.css'

function HighlightedExcerpt({
  text,
  startOffset,
  endOffset,
  span,
}: {
  text: string
  startOffset?: number | null
  endOffset?: number | null
  span?: string | null
}) {
  if (!text) {
    return <p className="muted small">系统未保存原文正文，仅展示已核验的证据片段。</p>
  }
  if (
    typeof startOffset === 'number' &&
    typeof endOffset === 'number' &&
    startOffset >= 0 &&
    endOffset > startOffset &&
    endOffset <= text.length
  ) {
    return (
      <div className="intel-excerpt">
        {text.slice(0, startOffset)}
        <mark className="intel-highlight">{text.slice(startOffset, endOffset)}</mark>
        {text.slice(endOffset)}
      </div>
    )
  }
  if (span && text.includes(span)) {
    const idx = text.indexOf(span)
    return (
      <div className="intel-excerpt">
        {text.slice(0, idx)}
        <mark className="intel-highlight">{span}</mark>
        {text.slice(idx + span.length)}
      </div>
    )
  }
  return <div className="intel-excerpt">{text}</div>
}

export function EvidenceDrawer({
  evidenceId,
  context,
  onNavigateEvidence,
  onClose,
}: {
  evidenceId: string
  context?: EvidenceDrawerContext
  onNavigateEvidence?: (nextId: string) => void
  onClose: () => void
}) {
  const [data, setData] = useState<EvidenceLookupPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [selectedSegIdx, setSelectedSegIdx] = useState<number>(-1)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setSelectedSegIdx(-1)
    fetchEvidenceLookup(evidenceId)
      .then((res) => {
        if (!cancelled) setData(res)
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [evidenceId])

  const art = data?.article
  const allSegments: EvidenceSegment[] = data?.all_evidence_segments || []
  const activeEv: EvidenceSegment | null =
    selectedSegIdx >= 0 && selectedSegIdx < allSegments.length
      ? allSegments[selectedSegIdx]
      : data?.evidence || (allSegments.length > 0 ? allSegments[0] : null)

  return (
    <div className="intel-drawer-backdrop" onClick={onClose} role="dialog" aria-label="证据追溯抽屉">
      <div className="intel-drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="intel-header-row">
          <div>
            <strong>原文证据追溯</strong>
            <div className="muted small">Ref: {evidenceId}</div>
          </div>
          <button type="button" className="intel-btn" onClick={onClose}>
            关闭
          </button>
        </div>

        {context &&
          (context.title ||
            (context.counterEvidence && context.counterEvidence.length > 0) ||
            (context.metricRefs && context.metricRefs.length > 0) ||
            context.note) && (
            <div className="intel-card" style={{ marginBottom: '0.65rem' }}>
              {context.title && (
                <div className="small" style={{ marginBottom: '0.3rem' }}>
                  <strong>关联判断：</strong> {context.title}
                </div>
              )}
              {context.metricRefs && context.metricRefs.length > 0 && (
                <div className="muted small" style={{ marginBottom: '0.3rem' }}>
                  统计依据：{context.metricRefs.join(' · ')}
                </div>
              )}
              {context.counterEvidence && context.counterEvidence.length > 0 && (
                <div style={{ marginTop: '0.3rem' }}>
                  <div className="muted small" style={{ marginBottom: '0.25rem' }}>
                    对照/反证文章（点击切换核验）：
                  </div>
                  <div className="intel-chip-row">
                    {context.counterEvidence.map((ce, i) => (
                      <button
                        key={`${ce.ref_id}-${i}`}
                        type="button"
                        className="intel-btn"
                        onClick={() => onNavigateEvidence?.(ce.ref_id)}
                      >
                        反证：{ce.label ? ce.label.slice(0, 32) : ce.ref_id.slice(0, 10)}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {context.note && (
                <div className="muted small" style={{ marginTop: '0.3rem' }}>
                  说明：{context.note}
                </div>
              )}
            </div>
          )}

        {loading && <p className="muted">定位原文与证据偏移中…</p>}
        {error && <p className="error">无法定位证据：{error}</p>}

        {art && (
          <>
            <div className="intel-card">
              <h3 style={{ marginBottom: '0.35rem' }}>{art.title || art.article_id}</h3>
              <div className="muted small">
                {art.source_country || '—'} · {art.source_name} · 发布于 {fmtDateTime(art.published_at)} (published_at)
              </div>
              <div className="intel-chip-row">
                <span className="intel-badge">情感: {art.sentiment_label}</span>
                <StanceBadge label={art.stance_label} />
                <span className="intel-badge">
                  立场归属: {art.expression_owner === 'quoted_actor' ? '引述对象 (quoted_actor)' : art.expression_owner}
                </span>
                {art.article_version_id && (
                  <span className="intel-badge">版本: {art.article_version_id.slice(0, 8)}</span>
                )}
              </div>
              <div className="intel-chip-row" style={{ marginTop: '0.55rem' }}>
                <Link to={`/articles/${art.article_id}`} className="intel-btn primary" onClick={onClose}>
                  打开完整文章页
                </Link>
                {art.url && (
                  <a href={art.url} target="_blank" rel="noreferrer" className="intel-btn">
                    访问原文链接 ↗
                  </a>
                )}
              </div>
            </div>

            {allSegments.length > 1 && (
              <div className="intel-card">
                <div className="muted small" style={{ marginBottom: '0.3rem' }}>
                  本文共提取 {allSegments.length} 条可核验证据片段（点击切换高亮）：
                </div>
                <div className="intel-chip-row">
                  {allSegments.map((seg, i) => {
                    const isActive = activeEv?.evidence_id === seg.evidence_id
                    return (
                      <button
                        key={`${seg.evidence_id}-${i}`}
                        type="button"
                        className={`intel-btn${isActive ? ' primary' : ''}`}
                        onClick={() => setSelectedSegIdx(i)}
                      >
                        片段 {i + 1} · {seg.analysis_task || 'span'}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {activeEv && (
              <div className="intel-card">
                <h4>定位证据片段 ({activeEv.evidence_id})</h4>
                <p style={{ margin: '0.3rem 0' }}>
                  <mark className="intel-highlight">{activeEv.text_span}</mark>
                </p>
                <div className="muted small">
                  任务: {activeEv.analysis_task} · 核验: {activeEv.validated ? '已核验偏移' : '摘录匹配'}
                  {activeEv.start_offset != null && activeEv.end_offset != null
                    ? ` · Offset [${activeEv.start_offset}, ${activeEv.end_offset})`
                    : ''}
                </div>
              </div>
            )}

            <div>
              <h4>原文上下文（高亮证据片段）</h4>
              <HighlightedExcerpt
                text={art.content_excerpt}
                startOffset={activeEv?.start_offset}
                endOffset={activeEv?.end_offset}
                span={activeEv?.text_span}
              />
            </div>

            {art.limitations.length > 0 && (
              <div className="intel-banner intel-banner-warn">
                <strong>数据来源与限制：</strong> {art.limitations.join(' ')}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
