import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CommandPalette } from './components/CommandPalette'
import { ErrorBoundary } from './components/ErrorBoundary'
import { EvidenceProvider } from './components/EvidenceContext'
import { AppShell } from './layouts/AppShell'
import { AlertsPage } from './pages/Alerts'
import { ArticleDetailPage } from './pages/ArticleDetail'
import { DailyBriefPage } from './pages/DailyBriefPage'
import { EventDetailPage } from './pages/EventDetail'
import { EvidenceExplorerPage } from './pages/EvidenceExplorerPage'
import { PeriodicResearchPage } from './pages/PeriodicResearchPage'
import { SystemPage } from './pages/System'
import { TimeWindowProvider } from './TimeWindowContext'
import './App.css'

export default function App() {
  return (
    <BrowserRouter>
      <TimeWindowProvider>
        <EvidenceProvider>
          <ErrorBoundary>
            <AppShell>
              <Routes>
                {/* V2 Primary Product Entries */}
                <Route path="/daily" element={<DailyBriefPage />} />
                <Route path="/research" element={<PeriodicResearchPage />} />

                {/* V2 Unified Evidence Explorer */}
                <Route path="/explorer" element={<Navigate to="/explorer/articles" replace />} />
                <Route path="/explorer/articles" element={<EvidenceExplorerPage tab="articles" />} />
                <Route path="/explorer/events" element={<EvidenceExplorerPage tab="events" />} />
                <Route path="/explorer/countries" element={<EvidenceExplorerPage tab="countries" />} />
                <Route path="/explorer/topics" element={<EvidenceExplorerPage tab="topics" />} />
                <Route path="/explorer/narratives" element={<EvidenceExplorerPage tab="narratives" />} />
                <Route path="/explorer/stance" element={<EvidenceExplorerPage tab="stance" />} />
                <Route path="/explorer/trends" element={<EvidenceExplorerPage tab="trends" />} />

                {/* Entity Detail Routes */}
                <Route path="/events/:id" element={<EventDetailPage />} />
                <Route path="/articles/:id" element={<ArticleDetailPage />} />

                {/* Auxiliary & Administration */}
                <Route path="/alerts" element={<AlertsPage />} />
                <Route path="/system" element={<SystemPage />} />

                {/* Legacy Route Compatibility */}
                <Route path="/" element={<Navigate to="/daily" replace />} />
                <Route path="/reports" element={<Navigate to="/daily" replace />} />
                <Route path="/outlook" element={<Navigate to="/daily#watchlist" replace />} />
                <Route path="/countries" element={<Navigate to="/explorer/countries" replace />} />
                <Route path="/topics" element={<Navigate to="/explorer/topics" replace />} />
                <Route path="/narratives" element={<Navigate to="/explorer/narratives" replace />} />
                <Route path="/stance" element={<Navigate to="/explorer/stance" replace />} />
                <Route path="/trends" element={<Navigate to="/explorer/trends" replace />} />
                <Route path="/events" element={<Navigate to="/explorer/events" replace />} />
                <Route path="*" element={<Navigate to="/daily" replace />} />
              </Routes>
            </AppShell>
            <CommandPalette />
          </ErrorBoundary>
        </EvidenceProvider>
      </TimeWindowProvider>
    </BrowserRouter>
  )
}
