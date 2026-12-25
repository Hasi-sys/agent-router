import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { apiPath } from './api'
import './EarlyAccessForm.css'

export default function EarlyAccessForm() {
  const [submitting, setSubmitting] = useState(false)
  const [submitted, setSubmitted] = useState(false)
  const [error, setError] = useState('')
  const submittingRef = useRef(false)

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    if (submittingRef.current) {
      return
    }

    setError('')

    const form = event.currentTarget
    const formData = new FormData(form)

    const payload = {
      full_name: String(
        formData.get('full_name') ?? '',
      ).trim(),

      email: String(
        formData.get('email') ?? '',
      ).trim().toLowerCase(),

      company_name: String(
        formData.get('company_name') ?? '',
      ).trim(),

      use_case: String(
        formData.get('use_case') ?? '',
      ).trim(),

      website: String(
        formData.get('website') ?? '',
      ).trim(),
    }

    if (
      payload.full_name.length < 2 ||
      payload.full_name.length > 100
    ) {
      setError('Please enter your full name.')
      return
    }

    if (
      !payload.email ||
      payload.email.length > 254
    ) {
      setError('Please enter a valid business email.')
      return
    }

    if (
      !payload.company_name ||
      payload.company_name.length > 150
    ) {
      setError('Please enter your company name.')
      return
    }

    if (
      payload.use_case.length < 10 ||
      payload.use_case.length > 2000
    ) {
      setError(
        'Please describe your use case in 10 to 2,000 characters.',
      )
      return
    }

    submittingRef.current = true
    setSubmitting(true)

    const controller = new AbortController()

    const timeout = window.setTimeout(() => {
      controller.abort()
    }, 30000)

    try {
      const response = await fetch(
        apiPath('/early-access'),
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json',
          },
          credentials: 'omit',
          cache: 'no-store',
          body: JSON.stringify(payload),
          signal: controller.signal,
        },
      )

      if (response.status === 429) {
        const retryAfter = Number(
          response.headers.get('Retry-After'),
        )

        if (
          Number.isFinite(retryAfter) &&
          retryAfter > 0
        ) {
          const minutes = Math.ceil(retryAfter / 60)

          setError(
            `Too many requests. Please try again in ${minutes} minute${minutes === 1 ? '' : 's'}.`,
          )
        } else {
          setError(
            'Too many requests. Please try again later.',
          )
        }

        return
      }

      if (response.status === 422) {
        setError(
          'Please check your email address and the information you entered.',
        )
        return
      }

      if (response.status === 413) {
        setError(
          'Your submission is too large. Please shorten your message.',
        )
        return
      }

      if (response.status === 503) {
        setError(
          'Early access is temporarily unavailable. Please try again later.',
        )
        return
      }

      if (!response.ok) {
        setError(
          'We could not submit your request. Please try again.',
        )
        return
      }

      const result = await response.json()

      if (result?.status !== 'ok') {
        setError(
          'We could not confirm your submission. Please try again.',
        )
        return
      }

      form.reset()
      setSubmitted(true)
    } catch {
      if (controller.signal.aborted) {
        setError(
          'The request timed out. We could not confirm your submission.',
        )
      } else {
        setError(
          'We could not confirm your request. Check your connection and try again.',
        )
      }
    } finally {
      window.clearTimeout(timeout)
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <section
      id="early-access"
      className="marketing-section early-access-section"
      aria-labelledby="early-access-title"
    >
      <div className="early-access-layout">
        <div className="early-access-intro">
          <span className="early-access-badge">
            Early access
          </span>

          <h2 id="early-access-title">
            Build smarter with Agent Router.
          </h2>

          <p>
            Tell us what you're building and how
            Agent Router could support your data
            enrichment workflows.
          </p>

          <ul className="early-access-benefits">
            <li>Connect multiple data providers</li>
            <li>Control enrichment costs</li>
            <li>Manage latency budgets</li>
            <li>Monitor routing performance</li>
          </ul>

          <p className="early-access-contact">
            Have a question?{' '}
            <a href="mailto:hello@agentrouterhq.com">
              hello@agentrouterhq.com
            </a>
          </p>
        </div>

        <div className="early-access-card">
          {submitted ? (
            <div
              className="early-access-success"
              role="status"
            >
              <div
                className="early-access-success-icon"
                aria-hidden="true"
              >
                &#10003;
              </div>

              <h3>Request received</h3>

              <p>
                Thank you for your interest in Agent
                Router. Your early access request has
                been received.
              </p>

              <p>
                We'll review your application and
                contact you by email if we have
                further updates.
              </p>

              <a
                href="#home"
                className="marketing-secondary"
              >
                Back to home
              </a>
            </div>
          ) : (
            <form
              className="early-access-form"
              onSubmit={handleSubmit}
              aria-busy={submitting}
            >
              <h3>Request early access</h3>

              <p className="early-access-description">
                All fields are required.
              </p>

              <div className="early-access-field">
                <label htmlFor="early-full-name">
                  Full name
                </label>

                <input
                  id="early-full-name"
                  name="full_name"
                  type="text"
                  placeholder="Alex Morgan"
                  autoComplete="name"
                  minLength={2}
                  maxLength={100}
                  required
                  disabled={submitting}
                />
              </div>

              <div className="early-access-field">
                <label htmlFor="early-email">
                  Business email
                </label>

                <input
                  id="early-email"
                  name="email"
                  type="email"
                  placeholder="alex@company.com"
                  autoComplete="email"
                  maxLength={254}
                  required
                  disabled={submitting}
                />
              </div>

              <div className="early-access-field">
                <label htmlFor="early-company">
                  Company name
                </label>

                <input
                  id="early-company"
                  name="company_name"
                  type="text"
                  placeholder="Your company"
                  autoComplete="organization"
                  maxLength={150}
                  required
                  disabled={submitting}
                />
              </div>

              <div className="early-access-field">
                <label htmlFor="early-use-case">
                  How would you use Agent Router?
                </label>

                <textarea
                  id="early-use-case"
                  name="use_case"
                  placeholder="We want to enrich company data in our CRM and reduce provider costs..."
                  rows={5}
                  minLength={10}
                  maxLength={2000}
                  aria-describedby="early-use-case-hint"
                  required
                  disabled={submitting}
                />

                <small id="early-use-case-hint">
                  10–2,000 characters. Do not include
                  API keys or confidential information.
                </small>
              </div>

              <div
                className="early-access-honeypot"
                aria-hidden="true"
                hidden
              >
                <label htmlFor="early-website">
                  Leave this field empty
                </label>

                <input
                  id="early-website"
                  name="website"
                  type="text"
                  autoComplete="off"
                  tabIndex={-1}
                  maxLength={500}
                />
              </div>

              {error && (
                <div
                  className="early-access-error"
                  role="alert"
                >
                  {error}
                </div>
              )}

              <button
                type="submit"
                className="marketing-primary early-access-submit"
                disabled={submitting}
              >
                {submitting
                  ? 'Submitting...'
                  : 'Request early access'}
              </button>

              <p className="early-access-privacy">
                We'll use your information to review
                your request and contact you about
                Agent Router early access.
              </p>
            </form>
          )}
        </div>
      </div>
    </section>
  )
}