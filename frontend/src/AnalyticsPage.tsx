import { apiPath } from './api'
import { useEffect, useState } from 'react'

type AnalyticsStats = {
  total_requests: number
  rejected_requests: number
  fallback_requests: number
  completed_requests: number
  successful_requests: number
  mock_requests: number
  failed_requests: number
  success_rate: number
  fallback_rate: number
  provider_usage: Record<string, number>
  estimated_total_cost: number
  average_latency_ms: number
}

type AnalyticsPageProps = {
  apiKey: string
}

function isAnalyticsStats(
  value: unknown
): value is AnalyticsStats {
  if (!value || typeof value !== 'object') {
    return false
  }

  const data = value as Record<string, unknown>

  const numericFields = [
    'total_requests',
    'rejected_requests',
    'fallback_requests',
    'completed_requests',
    'successful_requests',
    'mock_requests',
    'failed_requests',
    'success_rate',
    'fallback_rate',
    'estimated_total_cost',
    'average_latency_ms',
  ]

  if (
    !numericFields.every((field) => {
      const number = data[field]

      return (
        typeof number === 'number' &&
        Number.isFinite(number) &&
        number >= 0
      )
    })
  ) {
    return false
  }

  const providers = data.provider_usage

  return (
    data.status === 'ok' &&
    providers !== null &&
    typeof providers === 'object' &&
    !Array.isArray(providers) &&
    Object.values(providers).every(
      (count) =>
        typeof count === 'number' &&
        Number.isSafeInteger(count) &&
        count >= 0
    )
  )
}

export default function AnalyticsPage({
  apiKey,
}: AnalyticsPageProps) {
  const [stats, setStats] =
    useState<AnalyticsStats | null>(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshVersion, setRefreshVersion] =
    useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadAnalytics() {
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
            'Rate limit reached. Please try again later.'
          )
        }

        if (!response.ok) {
          throw new Error('Unable to load analytics.')
        }

        const data: unknown = await response.json()

        if (!isAnalyticsStats(data)) {
          throw new Error('Invalid analytics response.')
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
              : 'Unable to load analytics.'
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadAnalytics()

    return () => controller.abort()
  }, [apiKey, refreshVersion])

  function refreshAnalytics() {
    setLoading(true)
    setStats(null)
    setError('')
    setRefreshVersion((previous) => previous + 1)
  }

  const providers: Record<string, number> = stats
    ? {
        hunter: 0,
        apollo: 0,
        pdl: 0,
        ...stats.provider_usage,
      }
    : {}

  const providerTotal = Object.values(providers).reduce(
    (total, count) => total + count,
    0
  )

  const providerNames: Record<string, string> = {
    hunter: 'Hunter',
    apollo: 'Apollo',
    pdl: 'People Data Labs',
  }

  return (
    <section className="analytics-page">
      <div className="history-header">
        <h2>Performance Analytics</h2>

        <button
          className="logout-button"
          onClick={refreshAnalytics}
          disabled={loading}
        >
          {loading ? 'Loading...' : 'Refresh analytics'}
        </button>
      </div>

      <p>
        Monitor routing performance, provider
        distribution and estimated costs across
        your recorded requests.
      </p>

      {loading && (
        <p role="status">Loading analytics...</p>
      )}

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      {stats && (
        <>
          <div className="metrics-grid">
            <article className="metric-card">
              <h3>Total Requests</h3>
              <strong>
                {stats.total_requests.toLocaleString()}
              </strong>
            </article>

            <article className="metric-card">
              <h3>Success Rate</h3>
              <strong>
                {stats.total_requests > 0
                  ? `${stats.success_rate.toFixed(1)}%`
                  : '—'}
              </strong>
            </article>

            <article className="metric-card">
              <h3>Estimated Total Cost</h3>
              <strong>
                ${stats.estimated_total_cost.toFixed(2)}
              </strong>
            </article>

            <article className="metric-card">
              <h3>Fallback Rate</h3>
              <strong>
                {stats.total_requests > 0
                  ? `${stats.fallback_rate.toFixed(1)}%`
                  : '—'}
              </strong>
            </article>
          </div>

          <div className="analytics-grid">
            <section className="analytics-card">
              <h3>Provider Distribution</h3>

              {Object.entries(providers).map(
                ([provider, count]) => {
                  const percentage =
                    providerTotal > 0
                      ? (count / providerTotal) * 100
                      : 0

                  return (
                    <div
                      className="analytics-provider"
                      key={provider}
                    >
                      <div className="analytics-bar-label">
                        <span>
                          {providerNames[provider] ??
                            provider}
                        </span>

                        <strong>
                          {count.toLocaleString()}
                          {' '}
                          ({percentage.toFixed(1)}%)
                        </strong>
                      </div>

                      <div
                        className="analytics-track"
                        role="progressbar"
                        aria-label={
                          providerNames[provider] ??
                          provider
                        }
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={percentage}
                      >
                        <div
                          className="analytics-fill"
                          style={{
                            width: `${percentage}%`,
                          }}
                        />
                      </div>
                    </div>
                  )
                }
              )}

              <p className="analytics-note">
                Distribution by recorded provider,
                not individual provider attempts.
              </p>
            </section>

            <section className="analytics-card">
              <h3>Request Outcomes</h3>

              <dl className="analytics-details">
                <dt>Successful requests</dt>
                <dd>{stats.successful_requests}</dd>

                <dt>Failed requests</dt>
                <dd>{stats.failed_requests}</dd>

                <dt>Rejected requests</dt>
                <dd>{stats.rejected_requests}</dd>

                <dt>Mock requests</dt>
                <dd>{stats.mock_requests}</dd>

                <dt>Completed requests</dt>
                <dd>{stats.completed_requests}</dd>

                <dt>Fallback requests</dt>
                <dd>{stats.fallback_requests}</dd>
              </dl>
            </section>

            <section className="analytics-card">
              <h3>Routing Performance</h3>

              <dl className="analytics-details">
                <dt>Average estimated latency</dt>
                <dd>
                  {stats.completed_requests > 0
                    ? `${stats.average_latency_ms.toLocaleString()} ms`
                    : '—'}
                </dd>

                <dt>Estimated cost per completed request</dt>
                <dd>
                  {stats.completed_requests > 0
                    ? `$${(
                        stats.estimated_total_cost /
                        stats.completed_requests
                      ).toFixed(4)}`
                    : '—'}
                </dd>
              </dl>

              <p className="analytics-note">
                Costs and average latency are estimates,
                not actual billing or measured latency.
              </p>
            </section>
          </div>
        </>
      )}
    </section>
  )
}