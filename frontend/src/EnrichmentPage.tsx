import { useEffect, useRef, useState } from 'react'
import EnrichmentForm from './EnrichmentForm'
import type { EnrichmentInput } from './EnrichmentForm'

type EnrichmentPageProps = {
  apiKey: string
}

export default function EnrichmentPage({
  apiKey,
}: EnrichmentPageProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const [result, setResult] =
    useState<Record<string, unknown> | null>(null)

  const activeRequest =
    useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      activeRequest.current?.abort()
    }
  }, [])

  async function runEnrichment(
    request: EnrichmentInput
  ) {
    if (activeRequest.current) return

    const controller = new AbortController()
    activeRequest.current = controller

    setBusy(true)
    setError('')
    setResult(null)

    try {
      const response = await fetch('/api/enrich', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'x-api-key': apiKey,
        },
        body: JSON.stringify(request),
        cache: 'no-store',
        redirect: 'error',
        signal: controller.signal,
      })

      const data = await response.json().catch(() => null)

      if (controller.signal.aborted) return

      if (response.status === 401) {
        throw new Error(
          'Session expired. Please sign out and sign in again.'
        )
      }

      if (response.status === 429) {
        throw new Error(
          'Monthly usage or request rate limit reached.'
        )
      }

      if (response.status === 422) {
        throw new Error(
          'Invalid request. Please check your input.'
        )
      }

      if (!response.ok) {
        const reason =
          typeof data?.reason === 'string'
            ? data.reason.replaceAll('_', ' ')
            : 'Unable to complete enrichment'

        const reference =
          typeof data?.request_id === 'string'
            ? ` Request ID: ${data.request_id}`
            : ''

        throw new Error(`${reason}.${reference}`)
      }

      if (
        !data ||
        typeof data !== 'object' ||
        typeof data.request_id !== 'string' ||
        typeof data.status !== 'string'
      ) {
        throw new Error('Invalid enrichment response.')
      }

      setResult(data)
    } catch (err) {
      if (!controller.signal.aborted) {
        if (err instanceof TypeError) {
          setError(
            'Connection failed. Check request history before retrying.'
          )
        } else {
          setError(
            err instanceof Error
              ? err.message
              : 'Enrichment request failed.'
          )
        }
      }
    } finally {
      if (activeRequest.current === controller) {
        activeRequest.current = null
      }

      if (!controller.signal.aborted) {
        setBusy(false)
      }
    }
  }

  return (
    <>
      <EnrichmentForm
        busy={busy}
        onSubmit={(request) => {
          void runEnrichment(request)
        }}
      />

      {busy && (
        <p role="status">
          Processing your enrichment request...
        </p>
      )}

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      {result && (
        <section className="enrichment-card">
          <h2>Enrichment Results</h2>

          <pre
            style={{
              whiteSpace: 'pre-wrap',
              overflowWrap: 'anywhere',
            }}
          >
            {JSON.stringify(result, null, 2)}
          </pre>
        </section>
      )}
    </>
  )
}