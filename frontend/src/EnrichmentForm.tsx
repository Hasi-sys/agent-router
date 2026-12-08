import { useState } from 'react'
import type { FormEvent } from 'react'

const dataOptions = {
  employee_count: ['employee_count'],
  verified_email: ['verified_email'],
  vp_sales: ['vp_sales'],
  contacts: ['verified_email', 'vp_sales'],
}

type DataOption = keyof typeof dataOptions

export type EnrichmentInput = {
  domain: string
  need: string[]
  max_cost: number | null
  max_latency_ms: number | null
}

type EnrichmentFormProps = {
  onSubmit: (request: EnrichmentInput) => void
  busy: boolean
}

export default function EnrichmentForm({
  onSubmit,
  busy,
}: EnrichmentFormProps) {
  const [domain, setDomain] = useState('')
  const [dataOption, setDataOption] =
    useState<DataOption>('employee_count')

  const [maxCost, setMaxCost] = useState('0.11')
  const [maxLatency, setMaxLatency] = useState('5000')
  const [error, setError] = useState('')

  function handleSubmit(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault()

    if (busy) return

    setError('')

    const normalizedDomain = domain.trim().toLowerCase()

    const domainPattern =
      /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$/

    if (
      normalizedDomain.length > 253 ||
      !domainPattern.test(normalizedDomain)
    ) {
      setError(
        'Enter a valid company domain, such as stripe.com.'
      )
      return
    }

    const cost =
      maxCost.trim() === '' ? null : Number(maxCost)

    const latency =
      maxLatency.trim() === '' ? null : Number(maxLatency)

    if (
      cost !== null &&
      (!Number.isFinite(cost) || cost <= 0)
    ) {
      setError('Maximum cost must be greater than zero.')
      return
    }

    if (
      latency !== null &&
      (!Number.isSafeInteger(latency) || latency <= 0)
    ) {
      setError(
        'Maximum latency must be a positive whole number.'
      )
      return
    }

    onSubmit({
      domain: normalizedDomain,
      need: dataOptions[dataOption],
      max_cost: cost,
      max_latency_ms: latency,
    })
  }

  return (
    <section className="enrichment-card">
      <h2>New Enrichment Request</h2>

      <p>
        Enrich company data using intelligent API routing.
      </p>

      <form
        className="enrichment-form"
        onSubmit={handleSubmit}
      >
        <label htmlFor="enrichment-domain">
          Company domain
        </label>

        <input
          id="enrichment-domain"
          type="text"
          placeholder="stripe.com"
          value={domain}
          onChange={(event) =>
            setDomain(event.target.value)
          }
          autoComplete="off"
          spellCheck={false}
          maxLength={253}
          disabled={busy}
          required
        />

        <label htmlFor="enrichment-need">
          Required data
        </label>

        <select
          id="enrichment-need"
          value={dataOption}
          onChange={(event) =>
            setDataOption(
              event.target.value as DataOption
            )
          }
          disabled={busy}
        >
          <option value="employee_count">
            Employee count
          </option>

          <option value="verified_email">
            Verified emails
          </option>

          <option value="vp_sales">
            VP of Sales
          </option>

          <option value="contacts">
            Verified emails and VP of Sales
          </option>
        </select>

        <div className="enrichment-limits">
          <div>
            <label htmlFor="enrichment-cost">
              Maximum estimated cost (USD)
            </label>

            <input
              id="enrichment-cost"
              type="number"
              min="0"
              step="any"
              value={maxCost}
              onChange={(event) =>
                setMaxCost(event.target.value)
              }
              disabled={busy}
            />
          </div>

          <div>
            <label htmlFor="enrichment-latency">
              Maximum latency (ms)
            </label>

            <input
              id="enrichment-latency"
              type="number"
              min="1"
              step="1"
              value={maxLatency}
              onChange={(event) =>
                setMaxLatency(event.target.value)
              }
              disabled={busy}
            />
          </div>
        </div>

        <p className="enrichment-hint">
          Cost and latency limits are optional.
          Clear a field to remove its limit.
          Costs are estimates, not final billing amounts.
        </p>

        {error && (
          <p className="login-error" role="alert">
            {error}
          </p>
        )}

        <button
          className="login-button"
          type="submit"
          disabled={busy}
        >
          {busy
            ? 'Running enrichment...'
            : 'Run enrichment'}
        </button>
      </form>
    </section>
  )
}