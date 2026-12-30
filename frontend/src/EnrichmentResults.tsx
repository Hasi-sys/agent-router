import ContactList from './ContactList'
import { splitResults } from './contactData'

type EnrichmentResultsProps = {
  result: Record<string, unknown>
}

function formatText(value: unknown): string {
  return typeof value === 'string' && value.trim()
    ? value
    : '—'
}

function formatNumber(value: unknown): string {
  return typeof value === 'number' &&
    Number.isFinite(value)
    ? value.toLocaleString()
    : '—'
}

function formatCost(value: unknown): string {
  return typeof value === 'number' &&
    Number.isFinite(value)
    ? `$${value.toFixed(2)}`
    : '—'
}

function formatLatency(value: unknown): string {
  return typeof value === 'number' &&
    Number.isFinite(value)
    ? `${value.toLocaleString()} ms`
    : '—'
}

function formatProvider(value: unknown): string {
  switch (value) {
    case 'pdl':
      return 'People Data Labs'
    case 'apollo':
      return 'Apollo'
    case 'hunter':
      return 'Hunter'
    default:
      return formatText(value)
  }
}

function formatData(value: unknown): string {
  if (value === null || value === undefined) {
    return 'Not available'
  }

  if (Array.isArray(value) && value.length === 0) {
    return 'No matching results found'
  }

  if (typeof value === 'number') {
    return formatNumber(value)
  }

  if (typeof value === 'string') {
    return value
  }

  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No'
  }

  return JSON.stringify(value, null, 2)
}

export default function EnrichmentResults({
  result,
}: EnrichmentResultsProps) {
  const status = formatText(result.status)

  const data =
    result.result &&
    typeof result.result === 'object' &&
    !Array.isArray(result.result)
      ? (result.result as Record<string, unknown>)
      : null

  const { contacts, other, hasList } = splitResults(data ?? {})
  const fallbackUsed = result.fallback_used === true

  return (
    <section className="enrichment-card result-card">
      <div className="result-header">
        <h2>Enrichment Results</h2>

        <span
          className={
            status === 'success'
              ? 'result-status success'
              : 'result-status neutral'
          }
        >
          {status.toUpperCase()}
        </span>
      </div>

      <p className="result-domain">
        {formatText(result.domain)}
      </p>

      <div className="result-metrics">
        <article className="metric-card">
          <h3>Estimated Cost</h3>
          <strong>{formatCost(result.cost)}</strong>
        </article>

        <article className="metric-card">
          <h3>Measured Provider Latency</h3>
          <strong>
            {formatLatency(
              result.actual_provider_latency_ms
            )}
          </strong>
        </article>

        <article className="metric-card">
          <h3>Estimated Latency</h3>
          <strong>
            {formatLatency(result.latency_ms)}
          </strong>
        </article>
      </div>

      {hasList && <ContactList contacts={contacts} />}

      <div className="result-section">
        <h3>Routing Information</h3>

        <dl className="result-details">
          <dt>Selected provider</dt>
          <dd>{formatProvider(result.provider)}</dd>

          <dt>Original provider</dt>
          <dd>
            {formatProvider(result.original_provider)}
          </dd>

          <dt>Fallback used</dt>
          <dd>
            {typeof result.fallback_used === 'boolean'
              ? fallbackUsed
                ? 'Yes'
                : 'No'
              : '—'}
          </dd>

          {fallbackUsed && (
            <>
              <dt>Fallback reason</dt>
              <dd>
                {formatText(
                  result.fallback_reason
                ).replaceAll('_', ' ')}
              </dd>
            </>
          )}

          <dt>Request ID</dt>
          <dd>{formatText(result.request_id)}</dd>
        </dl>
      </div>

      {(!hasList || other.length > 0) && (
        <div className="result-section">
          <h3>Enriched Data</h3>

          {other.length > 0 ? (
            <div className="result-data">
              {other.map(
                ([key, value]) => (
                  <div
                    className="result-data-item"
                    key={key}
                  >
                    <h4>{key.replaceAll('_', ' ')}</h4>

                    <pre>{formatData(value)}</pre>
                  </div>
                )
              )}
            </div>
          ) : (
            <p>No enrichment data returned.</p>
          )}
        </div>
      )}

      <details className="result-raw">
        <summary>View full API response</summary>

        <pre>
          {JSON.stringify(result, null, 2)}
        </pre>
      </details>
    </section>
  )
}