import { useEffect, useState } from 'react'
import { logout, restoreSession } from './session'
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

  const [checkingSession, setCheckingSession] = useState(true)
  const [restoreError, setRestoreError] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const [logoutError, setLogoutError] = useState('')
  const [sessionMessage, setSessionMessage] = useState('')

  useEffect(() => {
    const controller = new AbortController()

    async function checkSession() {
      try {
        const customer = await restoreSession(controller.signal)

        if (controller.signal.aborted) return

        if (customer) {
          setSession({ apiKey: '', customer })
        }
      } catch {
        if (!controller.signal.aborted) {
          setRestoreError(true)
        }
      } finally {
        if (!controller.signal.aborted) {
          setCheckingSession(false)
        }
      }
    }

    void checkSession()

    return () => controller.abort()
  }, [])

  const customerId = session?.customer.customer_id

  useEffect(() => {
    function handleInvalidSession(event: Event) {
      const detail = (
        event as CustomEvent<{
          customerId: string
          status: number
        }>
      ).detail

      if (!customerId || detail?.customerId !== customerId) {
        return
      }

      setSession(null)
      setActivePage('Overview')
      setEnrichmentBusy(false)
      setLogoutError('')

      setSessionMessage(
        detail.status === 409
          ? 'Your workspace changed. Please sign in again.'
          : 'Your session has expired. Please sign in again.'
      )
    }

    window.addEventListener(
      'workspace-invalid',
      handleInvalidSession
    )

    return () => {
      window.removeEventListener(
        'workspace-invalid',
        handleInvalidSession
      )
    }
  }, [customerId])

  async function handleLogout() {
    if (enrichmentBusy || signingOut) return

    setSigningOut(true)
    setLogoutError('')

    try {
      await logout()
      setSession(null)
      setSessionMessage('')
      setActivePage('Overview')
    } catch {
      setLogoutError(
        'Sign-out could not be confirmed. Please try again.'
      )
    } finally {
      setSigningOut(false)
    }
  }

  if (checkingSession || signingOut) {
    return (
      <div className="login-page">
        <section className="login-card">
          <div className="login-brand">
            <h1>Agent Router</h1>
          </div>
          <p role="status">
            {signingOut
              ? 'Signing out...'
              : 'Restoring your workspace...'}
          </p>
        </section>
      </div>
    )
  }

  if (restoreError) {
    return (
      <div className="login-page">
        <section className="login-card">
          <div className="login-brand">
            <h1>Agent Router</h1>
          </div>
          <p role="alert">
            Unable to restore your workspace.
            Please check your connection and try again.
          </p>
          <button
            className="login-button"
            onClick={() => window.location.reload()}
          >
            Try again
          </button>
        </section>
      </div>
    )
  }

  if (!session) {
    return (
      <Login
        notice={sessionMessage}
        onLogin={(apiKey, customer) => {
          setSessionMessage('')
          setLogoutError('')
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
          {logoutError && (
            <div className="login-error" role="alert">
              {logoutError}
            </div>
          )}
          {activePage === 'Overview' ? (
            <>
              <h2>Welcome to Agent Router</h2>
              <p>
                Route smarter. Reduce costs.
                Optimize performance.
              </p>

              <DashboardMetrics customerId={session.customer.customer_id} />
              <UsageCard customerId={session.customer.customer_id} />
            </>

            ) : activePage === 'Enrichment' ? (
              <EnrichmentPage
                customerId={session.customer.customer_id}
                busy={enrichmentBusy}
                setBusy={setEnrichmentBusy}
              />
            ) : activePage === 'Request History' ? (
              <RequestHistory customerId={session.customer.customer_id} />
            ) : activePage === 'Analytics' ? (
              <AnalyticsPage customerId={session.customer.customer_id} />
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