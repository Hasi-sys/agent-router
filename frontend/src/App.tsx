import { useState } from 'react'
import Login from './Login'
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

  const [session, setSession] = useState<{
    apiKey: string
    customer: CustomerIdentity
  } | null>(null)

  function handleLogout() {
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
              onClick={() => setActivePage(page)}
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

              <div className="metrics-grid">
                <article className="metric-card">
                  <h3>Total Requests</h3>
                  <strong>—</strong>
                </article>

                <article className="metric-card">
                  <h3>Success Rate</h3>
                  <strong>—</strong>
                </article>

                <article className="metric-card">
                  <h3>Average Latency</h3>
                  <strong>—</strong>
                </article>

                <article className="metric-card">
                  <h3>Estimated Cost</h3>
                  <strong>—</strong>
                </article>
              </div>
            </>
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