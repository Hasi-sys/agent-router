import { apiPath } from './api'
import { useEffect, useState } from 'react'

type DashboardStats = {
  total_requests: number
  success_rate: number
  average_latency_ms: number
  estimated_total_cost: number
}

type DashboardMetricsProps = {
  apiKey: string
}

export default function DashboardMetrics({
  apiKey,
}: DashboardMetricsProps) {
  const [stats, setStats] =
    useState<DashboardStats | null>(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshVersion, setRefreshVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadStats() {
      try {
        const response = await fetch(apiPath('/stats'), {
          headers: {
            'x-api-key': apiKey,
          },
          cache: 'no-store',
          redirect: 'error',
          signal: controller.signal,
        })

        if (response.status === 401) {
          throw new Error(
            'Session expired. Please sign out and sign in again.'
          )
        }

        if (response.status === 429) {
          throw new Error(
            'Rate limit exceeded. Please try again later.'
          )
        }

        if (!response.ok) {
          throw new Error('Unable to load dashboard metrics.')
        }

        const data: DashboardStats = await response.json()

        if (
          !data ||
          !Number.isFinite(data.total_requests) ||
          !Number.isFinite(data.success_rate) ||
          !Number.isFinite(data.average_latency_ms) ||
          !Number.isFinite(data.estimated_total_cost)
        ) {
          throw new Error('Invalid statistics response.')
        }

        if (!controller.signal.aborted) {
          setStats(data)
          setError('')
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setStats(null)
          setError(
            err instanceof Error
              ? err.message
              : 'Unable to connect to Agent Router.'
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadStats()

    return () => controller.abort()
  }, [apiKey, refreshVersion])

  function refreshMetrics() {
    setLoading(true)
    setError('')
    setStats(null)
    setRefreshVersion((previous) => previous + 1)
  }

  return (
    <>
      <button
        className="logout-button"
        onClick={refreshMetrics}
        disabled={loading}
      >
        {loading ? 'Loading metrics...' : 'Refresh metrics'}
      </button>

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      <div className="metrics-grid">
        <article className="metric-card">
          <h3>Total Requests</h3>
          <strong>
            {stats ? stats.total_requests.toLocaleString() : '—'}
          </strong>
        </article>

        <article className="metric-card">
          <h3>Success Rate</h3>
          <strong>
            {stats && stats.total_requests > 0
              ? `${stats.success_rate.toFixed(1)}%`
              : '—'}
          </strong>
        </article>

        <article className="metric-card">
          <h3>Average Estimated Latency</h3>
          <strong>
            {stats && stats.total_requests > 0
              ? `${stats.average_latency_ms.toFixed(0)} ms`
              : '—'}
          </strong>
        </article>

        <article className="metric-card">
          <h3>Estimated Cost</h3>
          <strong>
            {stats
              ? `$${stats.estimated_total_cost.toFixed(2)}`
              : '—'}
          </strong>
        </article>
      </div>

      {stats && stats.total_requests === 0 && (
        <p>No enrichment requests recorded yet.</p>
      )}
    </>
  )
}