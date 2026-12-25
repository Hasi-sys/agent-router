import './MarketingPage.css'
import EarlyAccessForm from './EarlyAccessForm'

const isPublicDomain =
  window.location.hostname === 'agentrouterhq.com' ||
  window.location.hostname === 'www.agentrouterhq.com'

const dashboardUrl = isPublicDomain
  ? 'https://app.agentrouterhq.com'
  : '/'

export default function MarketingPage() {
  return (
    <div className="marketing-site">
      <header className="marketing-header">
        <a href="#home" className="marketing-brand">
          <span className="marketing-logo">AR</span>
          Agent Router
        </a>

        <nav className="marketing-nav">
          <a href="#features">Features</a>
          <a href="#how-it-works">How it works</a>
          <a href="#developers">Developers</a>
        </nav>

        <a href={dashboardUrl} className="marketing-login">
          Sign in
        </a>
      </header>

      <main id="home">
        <section className="marketing-hero">
          <div className="hero-copy">
            <h1>
              One API.
              <span> Smarter data enrichment.</span>
            </h1>

            <p>
              Connect your workflows to multiple business data
              providers through one intelligent routing platform.
              Control estimated costs, manage latency budgets,
              and reduce dependency on a single provider.
            </p>

            <div className="hero-actions">
              <a
                href="#early-access"
                className="marketing-primary"
              >
                Request early access
              </a>

              <a href="#developers" className="marketing-secondary">
                Explore the API
              </a>
            </div>
          </div>

          <div className="routing-preview">
            <div className="preview-heading">
              Example routing decision
            </div>

            <div className="preview-request">
              <span>POST</span> /enrich
            </div>

            <div className="routing-node">
              Your application
            </div>

            <div className="routing-arrow">↓</div>

            <div className="routing-node router-node">
              Agent Router
              <small>Evaluate cost and latency budgets</small>
            </div>

            <div className="routing-arrow">↓</div>

            <div className="provider-preview">
              <div className="routing-node">
                People Data Labs
                <small>Primary provider</small>
              </div>

              <div className="routing-node">
                Apollo
                <small>Eligible fallback</small>
              </div>
            </div>
          </div>
        </section>

        <section id="features" className="marketing-section">
          <h2>Built for intelligent workflows</h2>

          <div className="marketing-feature-grid">
            <article>
              <h3>One unified API</h3>
              <p>
                Connect to supported enrichment providers
                through a single interface.
              </p>
            </article>

            <article>
              <h3>Cost controls</h3>
              <p>
                Set estimated provider spending limits for
                each enrichment request.
              </p>
            </article>

            <article>
              <h3>Provider fallback</h3>
              <p>
                Route to eligible alternatives when supported
                providers become unavailable.
              </p>
            </article>

            <article>
              <h3>Performance visibility</h3>
              <p>
                Monitor measured provider latency, usage,
                request history, and routing outcomes.
              </p>
            </article>
          </div>
        </section>

        <section id="how-it-works" className="marketing-section">
          <h2>How it works</h2>

          <div className="marketing-steps">
            <article>
              <h3>Submit a request</h3>
              <p>
                Specify a company domain, required data,
                and optional routing budgets.
              </p>
            </article>

            <article>
              <h3>Intelligent routing</h3>
              <p>
                Agent Router evaluates provider capabilities,
                availability, and configured limits.
              </p>
            </article>

            <article>
              <h3>Receive your results</h3>
              <p>
                Get enrichment data with routing details
                and performance measurements.
              </p>
            </article>
          </div>
        </section>

        <section id="developers" className="marketing-section">
          <h2>Designed for developers</h2>

          <p>
            Integrate company enrichment into your agents,
            applications, and automated workflows.
          </p>

          <pre className="marketing-code">
            {`POST /enrich
x-api-key: YOUR_CUSTOMER_API_KEY

{
  "domain": "example.com",
  "need": ["employee_count"],
  "max_cost": 0.11,
  "max_latency_ms": 5000
}`}
          </pre>
        </section>

        <EarlyAccessForm />
      </main>

      <footer className="marketing-footer">
        <strong>Agent Router</strong>
        <a href="mailto:hello@agentrouterhq.com">
          hello@agentrouterhq.com
        </a>
        <span>© {new Date().getFullYear()} Agent Router</span>
      </footer>
    </div>
  )
}