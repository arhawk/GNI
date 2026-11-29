import type { AssessmentsMeta, CanonicalAssessment } from '../../api'
import { ClassificationBadge } from '../narrative/IntelligenceHeader'

export function ExecutiveJudgmentPanel({
  judgment,
  classification = 'Observation',
  evidenceScopeNote,
  riskBannerText,
  riskHot = false,
  assessments,
  assessmentsMeta,
  analyzing,
  analyzeError,
  onGenerate,
  onRetryFailed,
}: {
  judgment: string
  classification?: string
  evidenceScopeNote?: string
  riskBannerText?: string
  riskHot?: boolean
  assessments?: Record<string, CanonicalAssessment>
  assessmentsMeta?: AssessmentsMeta | null
  analyzing?: boolean
  analyzeError?: string | null
  onGenerate?: (force: boolean) => void
  onRetryFailed?: (tasks: string[]) => void
}) {
  const status = assessmentsMeta?.status || (assessments && Object.keys(assessments).length > 0 ? 'ready' : 'pending')
  const taskStatuses = assessmentsMeta?.task_statuses || {}
  const failedTasks = Object.entries(taskStatuses)
    .filter(([, info]) => info.status === 'failed' || info.status === 'needs_review')
    .map(([key]) => key)

  return (
    <section className="v2-section" aria-label="Executive Judgment">
      <div className="v2-section-head">
        <h2 className="v2-section-title">1 · Executive Judgment（总体研判）</h2>
        <span className="v2-section-sub">结论前置 · 确定性判断与 AI 综合研判</span>
      </div>

      <div className="v2-judgment-panel">
        <div className="v2-judgment-head">
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px' }}>
            <ClassificationBadge value={classification} />
            {assessmentsMeta?.stale && (
              <span className="v2-badge v2-badge-hypothesis">缓存证据已变化 · 建议刷新</span>
            )}
          </div>

          {onGenerate && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
              <button
                type="button"
                className="gni-btn-secondary"
                disabled={analyzing}
                onClick={() => onGenerate(status !== 'pending')}
              >
                {analyzing
                  ? '研判生成中…'
                  : status === 'pending'
                    ? '生成 AI 综合研判'
                    : '刷新 AI 研判'}
              </button>
              {failedTasks.length > 0 && onRetryFailed && (
                <button
                  type="button"
                  className="gni-btn-secondary"
                  disabled={analyzing}
                  onClick={() => onRetryFailed(failedTasks)}
                >
                  重试异常任务 ({failedTasks.length})
                </button>
              )}
            </div>
          )}
        </div>

        <p className="v2-judgment-text">
          {judgment || '当前周期暂无可综合研判的涉华报道，维持常规监测。'}
        </p>

        {evidenceScopeNote && (
          <div className="muted small">{evidenceScopeNote}</div>
        )}

        {riskBannerText && (
          <div
            className={`v2-badge ${riskHot ? 'v2-badge-danger' : ''}`}
            style={{ alignSelf: 'flex-start', whiteSpace: 'normal' }}
          >
            {riskBannerText}
          </div>
        )}

        {analyzeError && (
          <div className="error small" role="alert">
            研判任务执行失败：{analyzeError}
          </div>
        )}
      </div>
    </section>
  )
}
