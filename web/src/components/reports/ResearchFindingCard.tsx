import { Link } from 'react-router-dom'
import { EvidenceChips } from '../narrative/EvidenceChips'
import { ClassificationBadge, formatDomainLabel } from '../narrative/IntelligenceHeader'
import type { ResearchFindingVM } from './reportAdapter'

export function ResearchFindingCard({
  finding,
  returnContextPath,
}: {
  finding: ResearchFindingVM
  returnContextPath?: string
}) {
  const rr = finding.researchRelevance
  const domains = rr?.domains || []
  const hasDetails =
    Boolean(finding.observation) ||
    Boolean(finding.context) ||
    Boolean(finding.interpretation) ||
    Boolean(rr && (domains.length > 0 || rr.relevance_explanation)) ||
    finding.counterEvidence.length > 0 ||
    finding.watchItems.length > 0

  const drillHref =
    finding.drilldownHref ||
    `/explorer/articles?q=${encodeURIComponent(finding.title.slice(0, 40))}${
      returnContextPath ? `&from=${encodeURIComponent(returnContextPath)}` : ''
    }`

  return (
    <article className="v2-finding-card">
      <div className="v2-finding-header">
        <ClassificationBadge value={finding.classification} />
        {finding.importance === 'high' && (
          <span className="v2-badge v2-badge-danger">高重要性</span>
        )}
        {finding.confidence && (
          <span className="v2-badge" title="主观模型置信度，不等于真实准确率">
            模型置信度：{finding.confidence}
          </span>
        )}
      </div>

      <h3 className="v2-finding-title">{finding.title}</h3>
      {finding.conclusion && (
        <p className="v2-finding-conclusion">{finding.conclusion}</p>
      )}

      {hasDetails && (
        <dl className="v2-finding-dl">
          {finding.observation && (
            <>
              <dt>Observation</dt>
              <dd>{finding.observation}</dd>
            </>
          )}
          {finding.context && (
            <>
              <dt>Context</dt>
              <dd>{finding.context}</dd>
            </>
          )}
          {finding.interpretation && (
            <>
              <dt>Interpretation</dt>
              <dd>{finding.interpretation}</dd>
            </>
          )}
          {rr && (domains.length > 0 || rr.relevance_explanation) && (
            <>
              <dt>Research Relevance</dt>
              <dd>
                {domains.length > 0 && (
                  <div className="gni-rr-domains" style={{ marginBottom: '4px' }}>
                    {domains.map((d) => (
                      <span key={d} className="gni-domain-pill">
                        {formatDomainLabel(d)}
                      </span>
                    ))}
                  </div>
                )}
                {rr.relevance_explanation && <div>{rr.relevance_explanation}</div>}
                {rr.transmission_channels && rr.transmission_channels.length > 0 && (
                  <div className="muted small">
                    潜在传导机制（假设，非既成经济事实）：{rr.transmission_channels.join('；')}
                  </div>
                )}
              </dd>
            </>
          )}
          {finding.counterEvidence.length > 0 && (
            <>
              <dt>Counter-evidence</dt>
              <dd>
                {finding.counterEvidence.slice(0, 2).map((c, idx) => (
                  <div key={c.article_id || idx}>
                    {c.source_name ? `[${c.source_name}${c.country_code ? `/${c.country_code}` : ''}] ` : ''}
                    {c.title}
                  </div>
                ))}
              </dd>
            </>
          )}
          {finding.watchItems.length > 0 && (
            <>
              <dt>Watchlist</dt>
              <dd>{finding.watchItems.join('；')}</dd>
            </>
          )}
        </dl>
      )}

      <div className="v2-finding-footer">
        <div>
          {finding.evidenceRefs.length > 0 ? (
            <EvidenceChips refs={finding.evidenceRefs} drawerContext={{ title: finding.title }} />
          ) : (
            <span className="muted small">暂无绑定原文摘录（可进入 Explorer 检索）</span>
          )}
        </div>
        <Link to={drillHref} className="small">
          在 Evidence Explorer 中核查 →
        </Link>
      </div>
    </article>
  )
}
