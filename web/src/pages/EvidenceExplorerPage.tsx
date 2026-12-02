import { Link, useSearchParams } from 'react-router-dom'
import { ExplorerNavigation, type ExplorerTabId } from '../components/explorer/ExplorerNavigation'
import { TimeFilter } from '../components/TimeFilter'
import { CountriesPage } from './Countries'
import { EventsPage } from './Events'
import { ExplorerPage } from './Explorer'
import { NarrativesPage } from './Narratives'
import { SentimentStancePage } from './SentimentStance'
import { TopicsPage } from './Topics'
import { TrendsPage } from './Trends'

export function EvidenceExplorerPage({ tab }: { tab: ExplorerTabId }) {
  const [searchParams] = useSearchParams()
  const fromPath = searchParams.get('from')

  return (
    <div className="v2-workbench-page">
      {fromPath && (
        <div className="v2-context-bar">
          <span>当前从报告上下文下钻至 Evidence Explorer</span>
          <Link to={fromPath}>← 返回原报告</Link>
        </div>
      )}

      <header className="v2-report-header">
        <div className="v2-report-header-top">
          <div>
            <div className="v2-eyebrow">EVIDENCE EXPLORER · 证据探索工作台</div>
            <h1 className="v2-report-title">多维证据与研究探索</h1>
          </div>
          <TimeFilter />
        </div>
        <ExplorerNavigation />
      </header>

      <div key={tab}>
        {tab === 'articles' && <ExplorerPage />}
        {tab === 'events' && <EventsPage />}
        {tab === 'countries' && <CountriesPage />}
        {tab === 'topics' && <TopicsPage />}
        {tab === 'narratives' && <NarrativesPage />}
        {tab === 'stance' && <SentimentStancePage />}
        {tab === 'trends' && <TrendsPage />}
      </div>
    </div>
  )
}
