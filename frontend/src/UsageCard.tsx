import { apiPath } from './api'
import { useEffect, useState } from 'react'

type CustomerUsage = {
  monthly_limit: number
  used_requests: number
  remaining_requests: number
}

type UsageCardProps = {
  apiKey: string
}

export default function UsageCard({
  apiKey,
}: UsageCardProps) {
  const [usage, setUsage] =
    useState<CustomerUsage | null>(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshVersion, setRefreshVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadUsage() {
      try {
        const response = await fetch(apiPath('/usage'), {
          headers: {
            'x-api-key': apiKey,
          },
          cache: 'no-store',
          redirect: 'error',
          signal: controller.signal,
        })

        if (response.status === 401) {
          throw new Error(
            'Session expired. Please sign in again.'
          )
        }

        if (response.status === 429) {
          throw new Error(
            'Rate limit reached. Please try again later.'
          )
        }

        if (!response.ok) {
          throw new Error('Unable to load monthly usage.')
        }

        const data: CustomerUsage = await response.json()

        if (
          !data ||
          !Number.isInteger(data.monthly_limit) ||
          !Number.isInteger(data.used_requests) ||
          !Number.isInteger(data.remaining_requests) ||
          data.monthly_limit < 0 ||
          data.used_requests < 0 ||
          data.remaining_requests !==
            Math.max(0, data.monthly_limit - data.used_requests)
        ) {
          throw new Error('Invalid usage response.')
        }

        if (!controller.signal.aborted) {
          setUsage(data)
          setError('')
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setUsage(null)

          setError(
            err instanceof Error
              ? err.message
              : 'Unable to load customer usage.'
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadUsage()

    return () => controller.abort()
  }, [apiKey, refreshVersion])

  function refreshUsage() {
    setLoading(true)
    setError('')
    setUsage(null)
    setRefreshVersion((previous) => previous + 1)
  }

  const percentage = usage
    ? usage.monthly_limit > 0
      ? Math.min(
          100,
          (usage.used_requests / usage.monthly_limit) * 100
        )
      : 100
    : 0

  return (
    <section className="usage-card">
      <div className="usage-header">
        <h2>Monthly Usage</h2>

        <button
          className="logout-button"
          onClick={refreshUsage}
          disabled={loading}
        >
          {loading ? 'Loading...' : 'Refresh usage'}
        </button>
      </div>

      {loading && <p>Loading monthly allowance...</p>}

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      {usage && (
        <>
          <div className="usage-summary">
            <strong>
              {usage.used_requests.toLocaleString()}
              {' / '}
              {usage.monthly_limit.toLocaleString()}
            </strong>

            <span>{percentage.toFixed(1)}% used</span>
          </div>

          <div
            className="usage-progress"
            role="progressbar"
            aria-label="Monthly quota utilization"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percentage}
          >
            <div
              className={
                percentage >= 100
                  ? 'usage-fill exhausted'
                  : percentage >= 80
                    ? 'usage-fill warning'
                    : 'usage-fill'
              }
              style={{ width: `${percentage}%` }}
            />
          </div>

          <div className="usage-details">
            <div>
              <p>Used requests</p>
              <strong>
                {usage.used_requests.toLocaleString()}
              </strong>
            </div>

            <div>
              <p>Remaining requests</p>
              <strong>
                {usage.remaining_requests.toLocaleString()}
              </strong>
            </div>
          </div>

          {usage.remaining_requests === 0 && (
            <p className="login-error" role="alert">
              Monthly usage limit reached.
            </p>
          )}

          <p className="usage-footer">
            Usage resets at the beginning of each UTC
            calendar month.
          </p>
        </>
      )}
    </section>
  )
}