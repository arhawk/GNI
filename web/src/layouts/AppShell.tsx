import { useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { TopSearch } from '../components/TopSearch'

function resolvePageTitle(pathname: string): string {
  if (pathname === '/' || pathname.startsWith('/daily')) return 'Daily Intelligence Brief'
  if (pathname.startsWith('/research')) return 'Periodic Research'
  if (pathname.startsWith('/explorer')) return 'Evidence Explorer'
  if (pathname.startsWith('/events/')) return 'Event Detail'
  if (pathname.startsWith('/articles/')) return 'Article Detail'
  if (pathname.startsWith('/alerts')) return 'Signals & Alerts'
  if (pathname.startsWith('/system')) return 'System Administration'
  return 'Global Narrative Intelligence'
}

export function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const pageTitle = resolvePageTitle(location.pathname)

  const closeSidebar = () => setSidebarOpen(false)

  const openCommandPalette = () => {
    window.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'k', metaKey: true, bubbles: true }),
    )
  }

  return (
    <div className="v2-shell">
      <div
        className={`v2-mobile-backdrop${sidebarOpen ? ' open' : ''}`}
        onClick={closeSidebar}
        role="presentation"
      />

      <aside className={`v2-sidebar${sidebarOpen ? ' open' : ''}`} aria-label="主导航">
        <div className="v2-sidebar-top">
          <Link to="/daily" className="v2-brand" onClick={closeSidebar}>
            <div className="v2-brand-row">
              <span className="v2-brand-mark">GNI</span>
              <span className="v2-brand-tag">Research</span>
            </div>
            <span className="v2-brand-sub">Global Narrative Intelligence</span>
          </Link>

          <nav className="v2-nav-section" aria-label="Intelligence">
            <div className="v2-nav-label">Intelligence</div>
            <NavLink
              to="/daily"
              className={({ isActive }) => `v2-nav-link${isActive ? ' active' : ''}`}
              onClick={closeSidebar}
            >
              <span>Daily Brief</span>
            </NavLink>
            <NavLink
              to="/research"
              className={({ isActive }) => `v2-nav-link${isActive ? ' active' : ''}`}
              onClick={closeSidebar}
            >
              <span>Periodic Research</span>
            </NavLink>
          </nav>

          <nav className="v2-nav-section" aria-label="Research">
            <div className="v2-nav-label">Research</div>
            <NavLink
              to="/explorer"
              className={({ isActive }) => `v2-nav-link${isActive ? ' active' : ''}`}
              onClick={closeSidebar}
            >
              <span>Evidence Explorer</span>
            </NavLink>
          </nav>
        </div>

        <nav className="v2-sidebar-admin" aria-label="Administration">
          <div className="v2-nav-label">Administration</div>
          <NavLink
            to="/system"
            className={({ isActive }) => `v2-nav-link${isActive ? ' active' : ''}`}
            onClick={closeSidebar}
          >
            <span>System</span>
          </NavLink>
          <NavLink
            to="/alerts"
            className={({ isActive }) => `v2-nav-link${isActive ? ' active' : ''}`}
            onClick={closeSidebar}
          >
            <span>Signals &amp; Alerts</span>
          </NavLink>
        </nav>
      </aside>

      <div className="v2-main-col">
        <header className="v2-topbar">
          <button
            type="button"
            className="v2-menu-btn"
            aria-label="切换导航菜单"
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOpen((v) => !v)}
          >
            ☰
          </button>
          <div className="v2-page-title">{pageTitle}</div>
          <TopSearch />
          <button
            type="button"
            className="v2-cmdk-btn"
            onClick={openCommandPalette}
            title="⌘K 打开命令面板"
          >
            <span className="v2-status-dot" aria-hidden="true" />
            <span>⌘K 搜索</span>
          </button>
        </header>

        <main className="v2-main">{children}</main>
      </div>
    </div>
  )
}
