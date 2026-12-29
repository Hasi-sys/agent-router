import { login } from './session'
import { useState } from 'react'
import type { FormEvent } from 'react'

export type CustomerIdentity = {
  customer_id: string
  name: string
  monthly_limit: number
}

type LoginProps = {
  notice?: string
  onLogin: (
    apiKey: string,
    customer: CustomerIdentity
  ) => void
}

export default function Login({ onLogin, notice }: LoginProps) {
  const [apiKey, setApiKey] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (loading) return

    const key = apiKey.trim()

    setError('')

    if (!key) {
      setError('Please enter your customer API key.')
      return
    }

    setLoading(true)

    try {
      const customer = await login(key)

      setApiKey('')
      onLogin(key, customer)
    } catch (error) {
      setError(
        error instanceof Error && !(error instanceof TypeError)
          ? error.message
          : 'Unable to connect to Agent Router.'
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <section className="login-card">
        <div className="login-brand">
          <h1>Agent Router</h1>
          <p>Intelligent API Routing</p>
        </div>

        <h2>Welcome back</h2>
        <p>Sign in to your customer workspace.</p>

        {notice && (
          <div className="login-error" role="status">
            {notice}
          </div>
        )}

        <form onSubmit={handleLogin}>
          <label htmlFor="api-key">
            Customer API Key
          </label>

          <input
            id="api-key"
            type="password"
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
            placeholder="Enter your customer API key"
            autoComplete="off"
            spellCheck={false}
            disabled={loading}
            required
          />

          {error && (
            <div className="login-error" role="alert">
              {error}
            </div>
          )}

          <button
            className="login-button"
            type="submit"
            disabled={loading}
          >
            {loading ? 'Signing in...' : 'Sign in'}
          </button>
        </form>

        <p className="login-footer">
          Secure access to your Agent Router workspace.
        </p>
      </section>
    </div>
  )
}