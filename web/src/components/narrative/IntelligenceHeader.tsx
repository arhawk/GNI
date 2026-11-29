import { useState } from 'react'
import type { AssessmentsMeta, CanonicalAssessment, NarrativeFinding, ResearchRelevance } from '../../api'
import { useEvidenceDrawer } from '../EvidenceContext'
import { EvidenceChips } from './EvidenceChips'
import './narrative.css'

const DOMAIN_ZH: Record<string, string> = {
  Macroeconomy: '宏观经济',
  Trade: '国际贸易',
  Industry: '产业竞争',
  Technology: '科技竞争',
  Energy: '能源与资源',
  'Supply Chain': '全球供应链',
  Geopolitics: '地缘政治',
  'International Relations': '国际关系',
  'Regional Security': '区域安全',
}

export function formatDomainLabel(domain: string): string {
  return DOMAIN_ZH[domain] ? `${DOMAIN_ZH[domain]} (${domain})` : domain
}

export function ResearchRelevanceBox({ rr }: { rr?: ResearchRelevance | null }) {
  if (!rr) return null
  const domains = rr.domains || []
  const channels = rr.transmission_channels || []
  const expl = (rr.relevance_explanation || '').trim()
  if (domains.length === 0 && !expl && channels.length === 0) return null
  return (
    <div className="gni-rr-box">
      <div className="gni-rr-head">
        <span className="gni-kv-label" style={{ marginBottom: 0 }}>
          研究关联（Research Relevance）
        </span>
        {domains.length > 0 && (
          <div className="gni-rr-domains">
            {domains.map((d) => (
              <span key={d} className="gni-domain-pill">
                {formatDomainLabel(d)}
              </span>
            ))}
          </div>
        )}
      </div>
      {expl && <div className="small">{expl}</div>}
      {channels.length > 0 && (
        <div className="muted small">
          <strong>潜在传导机制：</strong>
          {channels.join('；')}
        </div>
      )}
    </div>
  )
}

function statusLabel(status?: string): { text: string; pill: string } {
  switch (status) {
    case 'completed':
      return { text: 'AI 情报解读已校验', pill: 'gni-pill-pos' }
    case 'needs_review':
      return { text: '已生成（部分项需人工复核）', pill: 'gni-pill-warn' }
    case 'partial':
      return { text: '部分任务已完成', pill: 'gni-pill-warn' }
    case 'failed':
      return { text: '解读任务失败（已回退规则报告）', pill: 'gni-pill-neg' }
    default:
      return { text: '仅规则统计基线（未生成 AI 解读）', pill: 'gni-pill-neu' }
  }
}

export function ClassificationBadge({ value }: { value: string }) {
  const norm = (value || 'interpretation').toLowerCase().replace(/-/g, '_')
  if (norm === 'fact') {
    return <span className="gni-cls-badge gni-cls-fact">Fact 事实</span>
  }
  if (norm === 'observation') {
    return <span className="gni-cls-badge gni-cls-obs">Observation 数据观察</span>
  }
  if (norm === 'reported_claim') {
    return <span className="gni-cls-badge gni-cls-claim">Reported Claim 报道转述</span>
  }
  if (norm === 'hypothesis') {
    return <span className="gni-cls-badge gni-cls-hypothesis">Hypothesis 待验证假设</span>
  }
  if (norm === 'forecast' || norm === 'outlook') {
    return <span className="gni-cls-badge gni-cls-forecast">Forecast 条件展望</span>
  }
  return <span className="gni-cls-badge gni-cls-inference">Interpretation 证据解释</span>
}

export function FindingsGrid({ findings }: { findings?: NarrativeFinding[] }) {
  const { openEvidence } = useEvidenceDrawer()
  if (!findings || findings.length === 0) return null
  return (
    <div className="gni-findings-grid">
      {findings.map((f, idx) => {
        const interpObj =
          f.interpretation && typeof f.interpretation === 'object' ? f.interpretation : null
        const interpText =
          typeof f.interpretation === 'string'
            ? f.interpretation
            : interpObj?.description || f.reasoning || ''
        const altExpl = interpObj?.alternative_explanations || []
        const counterRefs = f.counter_evidence || []
        const confidenceBasis = f.confidence_basis || []
        const watchItems = f.watch_items || []
        const badgeValue = f.information_type || f.classification

        return (
          <div key={f.finding_id || `${f.title}-${idx}`} className="gni-finding-card">
            <div className="gni-finding-top">
              <ClassificationBadge value={badgeValue} />
              {f.importance === 'high' && <span className="gni-pill gni-pill-neg">高重要</span>}
              <span
                className="gni-tag"
                title={confidenceBasis.length > 0 ? `置信度依据：${confidenceBasis.join('；')}` : undefined}
              >
                置信度: {f.confidence || 'medium'}
              </span>
              {f.needs_review && <span className="gni-pill gni-pill-warn">需复核</span>}
            </div>

            <strong>{f.title}</strong>
            <div className="small">{f.conclusion}</div>

            {(f.observation?.description ||
              f.context?.baseline ||
              f.context?.historical_comparison ||
              interpText) && (
              <div className="gni-finding-chain">
                {f.observation?.description && (
                  <div className="small">
                    <span className="gni-chain-tag">事实观察</span> {f.observation.description}
                  </div>
                )}
                {(f.context?.baseline || f.context?.historical_comparison) && (
                  <div className="muted small">
                    <span className="gni-chain-tag">历史背景</span>{' '}
                    {[f.context.baseline, f.context.historical_comparison].filter(Boolean).join(' · ')}
                  </div>
                )}
                {interpText && (
                  <div className="muted small">
                    <span className="gni-chain-tag">证据解释</span> {interpText}
                  </div>
                )}
                {altExpl.length > 0 && (
                  <div className="muted small">
                    <span className="gni-chain-tag">替代解释</span> {altExpl.join('；')}
                  </div>
                )}
              </div>
            )}

            <ResearchRelevanceBox rr={f.research_relevance} />

            {confidenceBasis.length > 0 && (
              <div className="muted small">置信度依据：{confidenceBasis.join('；')}</div>
            )}

            {counterRefs.length > 0 && (
              <div className="gni-ev-chips" style={{ marginTop: '0.1rem' }}>
                <span className="muted small">反证/对照：</span>
                {counterRefs.slice(0, 3).map((ce, ci) => (
                  <button
                    key={`${ce.ref_id}-${ci}`}
                    type="button"
                    className="gni-ev-chip"
                    onClick={() =>
                      openEvidence(ce.ref_id, {
                        title: `反证对照 · ${f.title}`,
                        metricRefs: f.supporting_metrics,
                      })
                    }
                  >
                    <span className="gni-ev-chip-kind">反证</span>
                    <span>{(ce.label || ce.ref_id).slice(0, 28)}</span>
                  </button>
                ))}
              </div>
            )}

            {(f.limitations || []).length > 0 && (
              <div className="muted small">局限：{(f.limitations || []).join('；')}</div>
            )}
            {watchItems.length > 0 && (
              <div className="small">
                <strong>后续观察：</strong> {watchItems.join('；')}
              </div>
            )}
            {(f.validation_notes || []).length > 0 && (
              <div className="gni-c-warn small">校验提示：{(f.validation_notes || []).join('；')}</div>
            )}

            <EvidenceChips
              refs={f.evidence_refs}
              drawerContext={{
                title: f.title,
                counterEvidence: counterRefs.map((c) => ({
                  ref_id: c.ref_id,
                  label: c.label,
                  type: c.type,
                })),
                metricRefs: f.supporting_metrics,
                note: (f.limitations || []).join('；') || undefined,
              }}
            />
          </div>
        )
      })}
    </div>
  )
}

export function IntelligenceHeader({
  assessments,
  assessmentsMeta,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
  title = '综合研判（Executive Judgment）',
  excludeFindingKeys,
}: {
  assessments?: Record<string, CanonicalAssessment>
  assessmentsMeta?: AssessmentsMeta
  analyzing: boolean
  analyzeError: string | null
  onGenerate: (force: boolean) => void
  onRetryFailed: (failedTasks: string[]) => void
  title?: string
  excludeFindingKeys?: Set<string>
}) {
  const [showValidation, setShowValidation] = useState(false)
  const st = statusLabel(assessmentsMeta?.status)
  const meta = assessmentsMeta?.meta
  const taskStatuses = assessmentsMeta?.task_statuses || {}
  const failedTasks = Object.entries(taskStatuses)
    .filter(([, info]) => info.status === 'failed')
    .map(([k]) => k)
  const validationIssues = Object.entries(taskStatuses)
    .map(([k, info]) => {
      const v = info.validation as
        | {
            numeric_issues?: string[]
            evidence_issues?: string[]
            reasoning_issues?: string[]
            dropped_count?: number
            downgraded_count?: number
          }
        | null
        | undefined
      const all = [
        ...(v?.numeric_issues || []),
        ...(v?.evidence_issues || []),
        ...(v?.reasoning_issues || []),
      ]
      return { key: k, title: info.title_zh || k, issues: all, dropped: v?.dropped_count || 0, downgraded: v?.downgraded_count || 0 }
    })
    .filter((x) => x.issues.length > 0)
  const execTask = assessments?.overall_situation_assessment
  const importantChanges = (execTask?.details?.important_changes || []) as string[]
  const mainDrivers = (execTask?.details?.main_drivers || []) as string[]
  const followUps = (execTask?.details?.follow_up_questions || []) as string[]

  return (
    <div>
      <div className="gni-intel-bar">
        <div>
          <div className="gni-intel-bar-left">
            <span className={`gni-pill ${st.pill}`}>{st.text}</span>
            {meta && meta.completed_tasks > 0 && (
              <span className="muted small">
                任务 {meta.completed_tasks}/{meta.total_tasks}
                {meta.model_versions?.length ? ` · 模型 ${meta.model_versions.join(', ')}` : ''}
              </span>
            )}
            {assessmentsMeta?.stale && (
              <span className="gni-pill gni-pill-warn">底层统计已更新，建议刷新解读</span>
            )}
          </div>
          {Object.keys(taskStatuses).length > 0 && (
            <div className="gni-intel-tasks-strip">
              {Object.entries(taskStatuses).map(([key, info]) => {
                const cls =
                  info.status === 'completed'
                    ? 'ok'
                    : info.status === 'failed'
                      ? 'err'
                      : info.status === 'needs_review' || info.status === 'degraded'
                        ? 'warn'
                        : ''
                return (
                  <span
                    key={key}
                    className={`gni-task-pill ${cls}`}
                    title={`${info.prompt_version || ''} · ${info.status}${info.error_message ? ` · ${info.error_message}` : ''}`}
                  >
                    {info.title_zh || key}: {info.status}
                  </span>
                )
              })}
            </div>
          )}
          {validationIssues.length > 0 && (
            <div style={{ marginTop: '0.35rem' }}>
              <button
                type="button"
                className="linkish"
                onClick={() => setShowValidation(!showValidation)}
              >
                {showValidation
                  ? '收起校验复核原因'
                  : `查看校验复核原因（${validationIssues.reduce((acc, x) => acc + x.issues.length, 0)} 项）`}
              </button>
              {showValidation && (
                <div className="gni-kv-box" style={{ marginTop: '0.35rem' }}>
                  {validationIssues.map((item) => (
                    <div key={item.key} style={{ marginBottom: '0.35rem' }}>
                      <strong>
                        {item.title}
                        {item.dropped > 0 ? ` · 剔除 ${item.dropped}` : ''}
                        {item.downgraded > 0 ? ` · 降级 ${item.downgraded}` : ''}
                      </strong>
                      <ul className="event-list" style={{ margin: '0.2rem 0 0' }}>
                        {item.issues.slice(0, 6).map((msg, i) => (
                          <li key={i} className="gni-c-warn small">
                            {msg}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {analyzeError && (
            <p className="gni-c-neg small" style={{ margin: '0.35rem 0 0' }}>
              触发解读失败（规则报告仍正常展示）：{analyzeError}
            </p>
          )}
        </div>

        <div className="gni-intel-bar-actions">
          {failedTasks.length > 0 && (
            <button
              type="button"
              className="gni-btn-secondary"
              disabled={analyzing}
              onClick={() => onRetryFailed(failedTasks)}
            >
              {analyzing ? '执行中…' : `重试失败任务 (${failedTasks.length})`}
            </button>
          )}
          <button
            type="button"
            className="gni-btn-primary"
            disabled={analyzing}
            onClick={() => onGenerate(Boolean(meta && meta.completed_tasks > 0))}
          >
            {analyzing
              ? '正在生成 AI 情报解读…'
              : meta && meta.completed_tasks > 0
                ? '刷新 AI 情报解读'
                : '生成 AI 情报解读'}
          </button>
        </div>
      </div>

      {execTask && (
        <div className="gni-intel-panel">
          <div className="gni-intel-panel-head">
            <h3>{title}</h3>
            <span className="muted small">
              Prompt: {execTask.prompt_version || '—'} · 状态: {execTask.status}
            </span>
          </div>
          {execTask.executive_summary && <p className="gni-intel-summary">{execTask.executive_summary}</p>}

          {(importantChanges.length > 0 || mainDrivers.length > 0) && (
            <div className="gni-two-col">
              {importantChanges.length > 0 && (
                <div className="gni-kv-box">
                  <div className="gni-kv-label">核心变化（Important Changes）</div>
                  <ul className="event-list" style={{ margin: 0 }}>
                    {importantChanges.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                </div>
              )}
              {mainDrivers.length > 0 && (
                <div className="gni-kv-box">
                  <div className="gni-kv-label">主要驱动因素（Main Drivers）</div>
                  <ul className="event-list" style={{ margin: 0 }}>
                    {mainDrivers.map((d, i) => (
                      <li key={i}>{d}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          <FindingsGrid
            findings={
              excludeFindingKeys && excludeFindingKeys.size > 0
                ? (execTask.key_findings || []).filter((f) => {
                    const k = (f.finding_id || f.title || '').trim().toLowerCase()
                    return !k || !excludeFindingKeys.has(k)
                  })
                : execTask.key_findings
            }
          />

          {((execTask.limitations || []).length > 0 || followUps.length > 0) && (
            <div className="gni-two-col">
              {(execTask.limitations || []).length > 0 && (
                <div className="gni-kv-box">
                  <div className="gni-kv-label">不确定性与局限（Uncertainties）</div>
                  <ul className="event-list" style={{ margin: 0 }}>
                    {(execTask.limitations || []).map((u, i) => (
                      <li key={i} className="muted">
                        {u}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {followUps.length > 0 && (
                <div className="gni-kv-box">
                  <div className="gni-kv-label">待进一步核查（Follow-up Questions）</div>
                  <ul className="event-list" style={{ margin: 0 }}>
                    {followUps.map((q, i) => (
                      <li key={i}>{q}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
