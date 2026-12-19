import { apiPath } from './api'
import { useEffect, useState } from 'react'
import EnrichmentResults from './EnrichmentResults'

type HistoryRequest = Record<string, unknown> & {
  request_id: string
  domain: string
  status: string
}

type RequestHistoryProps = {
  apiKey: string
}

function formatDate(value: unknown): string {
  if (typeof value !== 'string') return '—'

  const date = new Date(value)

  return Number.isNaN(date.getTime())
    ? '—'
    : date.toLocaleString()
}

function isHistoryRequest(
  value: unknown
): value is HistoryRequest {
  if (!value || typeof value !== 'object') {
    return false
  }

  const item = value as Record<string, unknown>

  return (
    typeof item.request_id === 'string' &&
    typeof item.domain === 'string' &&
    typeof item.status === 'string'
  )
}

export default function RequestHistory({
  apiKey,
}: RequestHistoryProps) {
  const [requests, setRequests] =
    useState<HistoryRequest[]>([])

  const [selectedId, setSelectedId] =
    useState<string | null>(null)

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [limit, setLimit] = useState(25)
  const [refreshVersion, setRefreshVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadHistory() {
      try {
        const response = await fetch(
          apiPath(`/requests?limit=${limit}`),
          {
            headers: {
              'x-api-key': apiKey,
            },
            cache: 'no-store',
            redirect: 'error',
            signal: controller.signal,
          }
        )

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
          throw new Error('Unable to load request history.')
        }

        const data: unknown = await response.json()

        if (
          !Array.isArray(data) ||
          !data.every(isHistoryRequest)
        ) {
          throw new Error('Invalid request history response.')
        }

        if (!controller.signal.aborted) {
          setRequests(data)
          setError('')
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setRequests([])
          setError(
            err instanceof Error
              ? err.message
              : 'Unable to load request history.'
          )
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadHistory()

    return () => controller.abort()
  }, [apiKey, limit, refreshVersion])

  function resetHistory() {
    setLoading(true)
    setError('')
    setRequests([])
    setSelectedId(null)
  }

  function refreshHistory() {
    resetHistory()
    setRefreshVersion((previous) => previous + 1)
  }

  const selected = requests.find(
    (item) => item.request_id === selectedId
  )

  return (
    <>
      <section className="enrichment-card history-card">
        <div className="history-header">
          <h2>Request History</h2>

          <button
            className="logout-button"
            onClick={refreshHistory}
            disabled={loading}
          >
            Refresh history
          </button>
        </div>

        <p>
          Review your previous enrichment requests.
        </p>

        <div className="history-controls">
          <label htmlFor="history-limit">
            Recent requests
          </label>

          <select
            id="history-limit"
            value={limit}
            disabled={loading}
            onChange={(event) => {
              resetHistory()
              setLimit(Number(event.target.value))
            }}
          >
            <option value={10}>Last 10</option>
            <option value={25}>Last 25</option>
            <option value={50}>Last 50</option>
            <option value={100}>Last 100</option>
          </select>
        </div>

        {loading && (
          <p role="status">Loading request history...</p>
        )}

        {error && (
          <p className="login-error" role="alert">
            {error}
          </p>
        )}

        {!loading && !error && requests.length === 0 && (
          <p>No enrichment requests recorded yet.</p>
        )}

        {!loading && !error && requests.length > 0 && (
          <div className="history-table-wrapper">
            <table className="history-table">
              <thead>
                <tr>
                  <th>Domain</th>
                  <th>Status</th>
                  <th>Provider</th>
                  <th>Estimated Cost</th>
                  <th>Measured Latency</th>
                  <th>Created</th>
                  <th>Details</th>
                </tr>
              </thead>

              <tbody>
                {requests.map((item) => (
                  <tr key={item.request_id}>
                    <td>{item.domain}</td>

                    <td>
                      <span
                        className={
                          item.status === 'success'
                            ? 'result-status success'
                            : 'result-status neutral'
                        }
                      >
                        {item.status}
                      </span>
                    </td>

                    <td>
                      {typeof item.provider === 'string'
                        ? item.provider.toUpperCase()
                        : '—'}
                    </td>

                    <td>
                      {typeof item.cost === 'number'
                        ? `$${item.cost.toFixed(2)}`
                        : '—'}
                    </td>

                    <td>
                      {typeof item.actual_provider_latency_ms
                        === 'number'
                        ? `${item.actual_provider_latency_ms} ms`
                        : '—'}
                    </td>

                    <td>{formatDate(item.created_at)}</td>

                    <td>
                      <button
                        className="logout-button"
                        aria-expanded={
                          selectedId === item.request_id
                        }
                        onClick={() =>
                          setSelectedId(
                            selectedId === item.request_id
                              ? null
                              : item.request_id
                          )
                        }
                      >
                        {selectedId === item.request_id
                          ? 'Close'
                          : 'View'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selected && (
        <>
          {typeof selected.reason === 'string' && (
            <p className="login-error" role="status">
              Request reason:{' '}
              {selected.reason.replaceAll('_', ' ')}
            </p>
          )}

          <EnrichmentResults
            key={selected.request_id}
            result={selected}
          />
        </>
      )}
    </>
  )
}