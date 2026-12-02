import { NavLink, useSearchParams } from 'react-router-dom'

export type ExplorerTabId =
  | 'articles'
  | 'events'
  | 'countries'
  | 'topics'
  | 'narratives'
  | 'stance'
  | 'trends'

const EXPLORER_TABS: Array<{ id: ExplorerTabId; label: string; path: string }> = [
  { id: 'articles', label: 'Articles', path: '/explorer/articles' },
  { id: 'events', label: 'Events', path: '/explorer/events' },
  { id: 'countries', label: 'Countries', path: '/explorer/countries' },
  { id: 'topics', label: 'Topics', path: '/explorer/topics' },
  { id: 'narratives', label: 'Narratives', path: '/explorer/narratives' },
  { id: 'stance', label: 'Sentiment & Stance', path: '/explorer/stance' },
  { id: 'trends', label: 'Trends', path: '/explorer/trends' },
]

export function ExplorerNavigation() {
  const [searchParams] = useSearchParams()
  const from = searchParams.get('from')
  const suffix = from ? `?from=${encodeURIComponent(from)}` : ''

  return (
    <nav className="v2-tabs" aria-label="Evidence Explorer 视图切换">
      {EXPLORER_TABS.map((t) => (
        <NavLink
          key={t.id}
          to={`${t.path}${suffix}`}
          className={({ isActive }) => `v2-tab${isActive ? ' active' : ''}`}
        >
          {t.label}
        </NavLink>
      ))}
    </nav>
  )
}
