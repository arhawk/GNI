import { Link } from 'react-router-dom'
import { EvidenceChips } from '../narrative/EvidenceChips'
import { ClassificationBadge, formatDomainLabel } from '../narrative/IntelligenceHeader'
import type { ResearchFindingVM } from './reportAdapter'

function isMachineDump(text?: string | null): boolean {
  if (!text) return false
  return /(?:^|\s)metric:[A-Z_]+:|article_count=|stance_coverage=|pct_change=|unclassified=/.test(text)
}

function cleanProse(text?: string | null): string {
  if (!text) return ''
  return text
    .replace(/[（(]\s*event\s+[0-9a-f]{6,}\s*[）)]/gi, '')
    .replace(/\bmetric:[A-Z0-9_:-]+/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim()
}

export function ResearchFindingCard({
  finding,
  returnContextPath,
}: {
  finding: ResearchFindingVM
  returnContextPath?: string
}) {
  const rr = finding.researchRelevance
  const domains = rr?.domains || []
  const cleanTitle = cleanProse(finding.title)
  const cleanConclusion = cleanProse(finding.conclusion)
  const cleanInterpretation =
    finding.interpretation && !isMachineDump(finding.interpretation)
      ? cleanProse(finding.interpretation)
      : ''
  const showInterpretation =
    Boolean(cleanInterpretation) && cleanInterpretation !== cleanConclusion
  const cleanObservation =
    finding.observation && !isMachineDump(finding.observation)
      ? cleanProse(finding.observation)
      : ''
  const showObservation =
    Boolean(cleanObservation) &&
    cleanObservation !== cleanConclusion &&
    cleanObservation !== cleanInterpretation

  const hasDetails =
    showObservation ||
    showInterpretation ||
    Boolean(rr && (domains.length > 0 || rr.relevance_explanation)) ||
    finding.counterEvidence.length > 0 ||
    finding.watchItems.length > 0

  const drillHref =
    finding.drilldownHref ||
    `/explorer/articles?q=${encodeURIComponent(cleanTitle.slice(0, 40))}${
      returnContextPath ? `&from=${encodeURIComponent(returnContextPath)}` : ''
    }`

  return (
    <article className="v2-finding-card">
      <div className="v2-finding-header">
        <ClassificationBadge value={finding.classification} />
        {finding.importance === 'high' && (
          <span className="v2-badge v2-badge-danger">高重要性</span>
        )}
      </div>

      <h3 className="v2-finding-title">{cleanTitle}</h3>
      {cleanConclusion && (
        <p className="v2-finding-conclusion">{cleanConclusion}</p>
      )}

      {hasDetails && (
        <dl className="v2-finding-dl">
          {showObservation && (
            <>
              <dt>核心事实</dt>
              <dd>{cleanObservation}</dd>
            </>
          )}
          {showInterpretation && (
            <>
              <dt>研判解读</dt>
              <dd>{cleanInterpretation}</dd>
            </>
          )}
          {rr && (domains.length > 0 || rr.relevance_explanation) && (
            <>
              <dt>研究关联</dt>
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
                {rr.relevance_explanation && <div>{cleanProse(rr.relevance_explanation)}</div>}
                {rr.transmission_channels && rr.transmission_channels.length > 0 && (
                  <div className="muted small">
                    潜在传导机制（研究假设）：{rr.transmission_channels.join('；')}
                  </div>
                )}
              </dd>
            </>
          )}
          {finding.counterEvidence.length > 0 && (
            <>
              <dt>反证</dt>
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
              <dt>后续观察</dt>
              <dd>{finding.watchItems.join('；')}</dd>
            </>
          )}
        </dl>
      )}

      <div className="v2-finding-footer">
        <div>
          {finding.evidenceRefs.length > 0 ? (
            <EvidenceChips refs={finding.evidenceRefs} drawerContext={{ title: cleanTitle }} />
          ) : (
            <span className="muted small">可在 Evidence Explorer 检索相关原文</span>
          )}
        </div>
        <Link to={drillHref} className="small">
          核查原文 →
        </Link>
      </div>
    </article>
  )
}
