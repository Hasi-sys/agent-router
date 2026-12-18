import { useState } from 'react'
import Login from './Login'
import DashboardMetrics from './DashboardMetrics'
import UsageCard from './UsageCard'
import EnrichmentPage from './EnrichmentPage'
import RequestHistory from './RequestHistory'
import AnalyticsPage from './AnalyticsPage'
import SettingsPage from './SettingsPage'
import type { CustomerIdentity } from './Login'
import './App.css'

const navigation = [
  'Overview',
  'Enrichment',
  'Request History',
  'Analytics',
  'Settings',
] as const

type Page = (typeof navigation)[number]

function App() {
  const [activePage, setActivePage] =
    useState<Page>('Overview')

  const [enrichmentBusy, setEnrichmentBusy] =
    useState(false)

  const [session, setSession] = useState<{
    apiKey: string
    customer: CustomerIdentity
  } | null>(null)

  function handleLogout() {
    if (enrichmentBusy) return

    setSession(null)
    setActivePage('Overview')
  }

  if (!session) {
    return (
      <Login
        onLogin={(apiKey, customer) => {
          setSession({ apiKey, customer })
        }}
      />
    )
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <h2>Agent Router</h2>
          <p>Intelligent API Routing</p>
        </div>

        <nav className="navigation">
          {navigation.map((page) => (
            <button
              key={page}
              className={
                activePage === page
                  ? 'nav-item active'
                  : 'nav-item'
              }
              disabled={enrichmentBusy}
              onClick={() => {
                if (!enrichmentBusy) {
                  setActivePage(page)
                }
              }}
              aria-current={
                activePage === page ? 'page' : undefined
              }
            >
              {page}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          Agent Router Workspace
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <h1>{activePage}</h1>
          <div className="account-actions">
      <span>{session.customer.name}</span>

      <button
        className="logout-button"
        onClick={handleLogout}
        disabled={enrichmentBusy}
      >
        Sign out
      </button>
    </div>
        </header>

        <section className="page-content">
          {activePage === 'Overview' ? (
            <>
              <h2>Welcome to Agent Router</h2>
              <p>
                Route smarter. Reduce costs.
                Optimize performance.
              </p>

              <DashboardMetrics apiKey={session.apiKey} />
              <UsageCard apiKey={session.apiKey} />
            </>

            ) : activePage === 'Enrichment' ? (
              <EnrichmentPage
                apiKey={session.apiKey}
                busy={enrichmentBusy}
                setBusy={setEnrichmentBusy}
              />
            ) : activePage === 'Request History' ? (
              <RequestHistory apiKey={session.apiKey} />
            ) : activePage === 'Analytics' ? (
              <AnalyticsPage apiKey={session.apiKey} />
            ) : activePage === 'Settings' ? (
              <SettingsPage
                apiKey={session.apiKey}
                customer={session.customer}
                onLogout={handleLogout}
              />
            ) : (
            <section className="page-panel">
              <h2>{activePage}</h2>
              <p>Coming soon.</p>
            </section>
          )}

        </section>
      </main>
    </div>
  )
}

export default App