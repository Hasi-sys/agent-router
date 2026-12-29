import { useState } from 'react'

type SettingsPageProps = {
  apiKey: string
  customer: {
    customer_id: string
    name: string
    monthly_limit: number
  }
  onLogout: () => void
}

export default function SettingsPage({
  apiKey,
  customer,
  onLogout,
}: SettingsPageProps) {
  const [copyMessage, setCopyMessage] = useState('')
  const [copyError, setCopyError] = useState(false)

  async function copyApiKey() {
    if (!apiKey) return
    setCopyMessage('')
    setCopyError(false)

    try {
      await navigator.clipboard.writeText(apiKey)
      setCopyMessage('API key copied to clipboard.')
    } catch {
      setCopyError(true)
      setCopyMessage(
        'Unable to copy the API key. Please use your securely stored original key.'
      )
    }
  }

  return (
    <section className="settings-page">
      <h2>Account Settings</h2>

      <p className="settings-description">
        Manage your Agent Router account and API
        credentials.
      </p>

      <div className="settings-grid">
        <section className="settings-card">
          <h3>Account Information</h3>

          <dl className="settings-details">
            <dt>Customer Name</dt>
            <dd>{customer.name}</dd>

            <dt>Customer ID</dt>
            <dd>{customer.customer_id}</dd>

            <dt>Monthly Request Allowance</dt>
            <dd>
              {customer.monthly_limit.toLocaleString()}
              {' requests'}
            </dd>
          </dl>

          <p className="settings-note">
            Account information reflects your current
            sign-in session.
          </p>
        </section>

        <section className="settings-card">
          <h3>API Key Management</h3>

          <p className="settings-description">
            Your customer API key authenticates
            requests to Agent Router.
          </p>

          <div className="settings-key-box">
            <code aria-label="Masked customer API key">
              ••••••••••••••••••••••••
            </code>

            <button
              type="button"
              className="logout-button"
              onClick={copyApiKey}
              disabled={!apiKey}
            >
              {!apiKey
                ? 'Key unavailable after refresh'
                : copyMessage && !copyError
                  ? 'Copied!'
                  : 'Copy API Key'}
            </button>
          </div>

          {copyMessage && (
            <p
              className={
                copyError
                  ? 'settings-copy-error'
                  : 'settings-copy-success'
              }
              role={copyError ? 'alert' : 'status'}
            >
              {copyMessage}
            </p>
          )}

          <h4>API Key Security</h4>

          <ul className="settings-security-list">
            <li>
              Never share your API key publicly.
            </li>

            <li>
              Store your API key securely.
            </li>

            <li>
              Never commit API keys to GitHub.
            </li>

            <li>
              Clear your clipboard after using
              your API key.
            </li>
          </ul>

          <h4>API Key Rotation</h4>

          <p className="settings-note">
            Contact Agent Router support to request
            key rotation if your credentials are
            compromised.
          </p>

          <p className="settings-note">
            Rotating your API key invalidates your
            previous key.
          </p>
        </section>

        <section className="settings-card">
          <h3>Session Security</h3>

          <p className="settings-description">
            Sign out to clear your current
            authenticated browser session.
          </p>

          <button
            type="button"
            className="settings-signout-button"
            onClick={onLogout}
          >
            Sign Out
          </button>
        </section>
      </div>
    </section>
  )
}