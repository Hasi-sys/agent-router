import { apiPath } from './api'
import { useState } from 'react'
import type { FormEvent } from 'react'

export type CustomerIdentity = {
  customer_id: string
  name: string
  monthly_limit: number
}

type LoginProps = {
  onLogin: (
    apiKey: string,
    customer: CustomerIdentity
  ) => void
}

export default function Login({ onLogin }: LoginProps) {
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
      const response = await fetch(apiPath('/auth/me'), {
        method: 'GET',
        headers: {
          'x-api-key': key,
        },
        cache: 'no-store',
        redirect: 'error',
      })

      if (response.status === 401) {
        setError('Invalid or inactive customer API key.')
        return
      }

      if (response.status === 403) {
        setError('A customer API key is required.')
        return
      }

      if (response.status === 429) {
        setError('Too many requests. Please try again later.')
        return
      }

      if (!response.ok) {
        setError('Authentication service is unavailable.')
        return
      }

      const customer: CustomerIdentity = await response.json()

      if (
        typeof customer.customer_id !== 'string' ||
        typeof customer.name !== 'string' ||
        typeof customer.monthly_limit !== 'number'
      ) {
        setError('Invalid authentication response.')
        return
      }

      setApiKey('')
      onLogin(key, customer)
    } catch {
      setError('Unable to connect to Agent Router.')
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