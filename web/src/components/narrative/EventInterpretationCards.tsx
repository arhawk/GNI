import { Link } from 'react-router-dom'
import type { CanonicalAssessment, EventInterpretation } from '../../api'
import { useEvidenceDrawer } from '../EvidenceContext'
import { EvidenceChips } from './EvidenceChips'
import { FindingsGrid, ResearchRelevanceBox } from './IntelligenceHeader'
import './narrative.css'

export function EventInterpretationCards({
  assessment,
  heading = '重点事件研究级深度解读（Event Interpretation）',
}: {
  assessment?: CanonicalAssessment
  heading?: string
}) {
  const { openEvidence } = useEvidenceDrawer()
  if (!assessment) return null
  const items: EventInterpretation[] = (assessment.details?.event_interpretations || []) as EventInterpretation[]
  const summary = assessment.executive_summary || ''
  const findings = assessment.key_findings || []
  if (!items.length && !summary && !findings.length) return null

  return (
    <div className="gni-intel-panel">
      <div className="gni-intel-panel-head">
        <h3>{heading}</h3>
        <span className="muted small">
          Prompt: {assessment.prompt_version || '—'} · 9 项研究模板（概述 / 最新进展 / 背景 / 媒体覆盖 / 跨国差异 / 研究关联 / 传导机制 / 反证限制 / 后续观察）
        </span>
      </div>
      {summary && <p className="gni-intel-summary">{summary}</p>}

      {items.length > 0 && (
        <div className="gni-event-interp-list">
          {items.map((ev) => {
            const counterRefs = ev.counter_evidence || []
            const confBasis = ev.confidence_basis || []
            return (
              <article key={ev.event_id} className="gni-event-interp-card">
                <div className="gni-intel-panel-head">
                  <h4>
                    <Link to={`/events/${ev.event_id}`}>{ev.title}</Link>
                  </h4>
                  <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center', flexWrap: 'wrap' }}>
                    {ev.current_status && <span className="gni-tag">状态: {ev.current_status}</span>}
                    <span
                      className="gni-tag"
                      title={confBasis.length > 0 ? `置信度依据：${confBasis.join('；')}` : undefined}
                    >
                      置信度: {ev.confidence || 'medium'}
                    </span>
                    {ev.needs_review && <span className="gni-pill gni-pill-warn">需复核</span>}
                  </div>
                </div>

                <div className="gni-event-interp-grid">
                  {ev.what_happened && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">1. 事件概述（Event Overview）</div>
                      <div>{ev.what_happened}</div>
                    </div>
                  )}
                  {ev.event_actual_changes && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">2. 最新进展（Latest Development）</div>
                      <div>{ev.event_actual_changes}</div>
                    </div>
                  )}
                  {ev.background && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">3. 必要背景（Background）</div>
                      <div>{ev.background}</div>
                    </div>
                  )}
                  {ev.coverage_attention_changes && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">4. 媒体报道与覆盖（Media Coverage）</div>
                      <div>{ev.coverage_attention_changes}</div>
                    </div>
                  )}
                  {ev.country_differences && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">5. 跨国报道差异（Cross-country Differences）</div>
                      <div>{ev.country_differences}</div>
                    </div>
                  )}
                  {ev.why_it_matters && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">研究价值说明（Why It Matters）</div>
                      <div>{ev.why_it_matters}</div>
                    </div>
                  )}
                  {ev.country_followup_timing && (
                    <div className="gni-kv-box">
                      <div className="gni-kv-label">各国首次报道 / 跟进时间</div>
                      <div>{ev.country_followup_timing}</div>
                    </div>
                  )}
                </div>

                <ResearchRelevanceBox rr={ev.research_relevance} />

                {((ev.media_viewpoints || []).length > 0 || (ev.what_to_monitor || []).length > 0) && (
                  <div className="gni-two-col">
                    {(ev.media_viewpoints || []).length > 0 && (
                      <div className="gni-kv-box">
                        <div className="gni-kv-label">主要媒体观点</div>
                        <ul className="event-list" style={{ margin: 0 }}>
                          {(ev.media_viewpoints || []).map((v, i) => (
                            <li key={i}>{v}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {(ev.what_to_monitor || []).length > 0 && (
                      <div className="gni-kv-box">
                        <div className="gni-kv-label">9. 后续观察事项（Watch Items）</div>
                        <ul className="event-list" style={{ margin: 0 }}>
                          {(ev.what_to_monitor || []).map((m, i) => (
                            <li key={i}>{m}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                {counterRefs.length > 0 && (
                  <div className="gni-ev-chips" style={{ margin: '0.35rem 0' }}>
                    <span className="muted small">8. 反证/对照视角：</span>
                    {counterRefs.slice(0, 3).map((ce, ci) => (
                      <button
                        key={`${ce.ref_id}-${ci}`}
                        type="button"
                        className="gni-ev-chip"
                        onClick={() => openEvidence(ce.ref_id, { title: `事件反证 · ${ev.title}` })}
                      >
                        <span className="gni-ev-chip-kind">反证</span>
                        <span>{(ce.label || ce.ref_id).slice(0, 30)}</span>
                      </button>
                    ))}
                  </div>
                )}

                {confBasis.length > 0 && (
                  <p className="muted small" style={{ margin: '0.25rem 0' }}>
                    置信度依据：{confBasis.join('；')}
                  </p>
                )}

                {(ev.limitations || []).length > 0 && (
                  <p className="muted small" style={{ margin: '0.35rem 0' }}>
                    反证与限制：{(ev.limitations || []).join('；')}
                  </p>
                )}

                <EvidenceChips
                  refs={ev.evidence_refs}
                  drawerContext={{
                    title: ev.title,
                    counterEvidence: counterRefs.map((c) => ({
                      ref_id: c.ref_id,
                      label: c.label,
                      type: c.type,
                    })),
                    note: (ev.limitations || []).join('；') || undefined,
                  }}
                />
              </article>
            )
          })}
        </div>
      )}

      <FindingsGrid findings={findings} />
      {(assessment.limitations || []).length > 0 && (
        <div className="gni-kv-box" style={{ marginTop: '0.5rem' }}>
          <div className="gni-kv-label">不确定性与局限（Uncertainties）</div>
          <ul className="event-list" style={{ margin: 0 }}>
            {(assessment.limitations || []).map((u, i) => (
              <li key={i} className="muted small">
                {u}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
