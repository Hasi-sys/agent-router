import { useEffect, useRef, useState } from 'react'
import { contactCsv, type Contact } from './contactData'
import './ContactList.css'

function download(contacts: Contact[]) {
  const file = new Blob([contactCsv(contacts)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = 'agent-router-contacts.csv'
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 30000)
}

type CardProps = {
  contact: Contact
  message: string
  onCopy: () => void
}

function ContactCard({ contact: c, message, onCopy }: CardProps) {
  const initials = (c.name || c.email).split(/\s+/).slice(0, 2)
    .map(part => part.charAt(0)).join('').toUpperCase()
  const details = [c.department, c.seniority, c.type].filter(Boolean)
    .map(label => label.replaceAll('_', ' ').trim().replace(/\s+/g, ' '))
    .filter((label, index, labels) =>
      labels.findIndex(item => item.toLowerCase() === label.toLowerCase()) === index
    )
    .join(' · ')

  return (
    <li className="ar-person">
      <div className="ar-person-head">
        <span className="ar-initials" aria-hidden="true">{initials}</span>
        <div className="ar-identity">
          <strong>{c.name || 'Email contact'}</strong>
          {c.title && <div>{c.title}</div>}
        </div>
        <span className="ar-badge" data-valid={c.verified}>{c.status}</span>
      </div>
      {details && <div className="ar-meta">{details}</div>}
      <div className="ar-email">
        <span>{c.email}</span>
        <button type="button" onClick={onCopy} aria-label={'Copy email ' + c.email}>
          Copy email
        </button>
      </div>
      <span role="status" className="ar-feedback">{message}</span>
      {c.confidence !== null && (
        <div className="ar-confidence">
          Confidence
          <meter min="0" max="100" value={c.confidence} aria-label="Email confidence" />
          <strong>{c.confidence}%</strong>
        </div>
      )}
      {(c.date || c.linkedin) && (
        <div className="ar-foot">
          {c.date && <span>Checked {c.date}</span>}
          {c.linkedin && (
            <a href={c.linkedin} target="_blank" rel="noopener noreferrer">
              LinkedIn profile ↗
            </a>
          )}
        </div>
      )}
    </li>
  )
}

export default function ContactList({ contacts }: { contacts: Contact[] }) {
  const [feedback, setFeedback] = useState<{ index: number, text: string } | null>(null)
  const attempt = useRef(0)

  useEffect(() => {
    if (feedback?.text !== 'Copied') return
    const timer = window.setTimeout(() => setFeedback(null), 2000)
    return () => window.clearTimeout(timer)
  }, [feedback])

  async function copy(index: number, email: string) {
    const id = ++attempt.current
    setFeedback(null)
    try {
      await navigator.clipboard.writeText(email)
      if (id === attempt.current) setFeedback({ index, text: 'Copied' })
    } catch {
      if (id === attempt.current) {
        setFeedback({ index, text: 'Select the email and copy it manually.' })
      }
    }
  }

  const verified = contacts.filter(c => c.verified).length
  return (
    <section className="ar-contacts result-section">
      <div className="ar-toolbar">
        <h3>Contacts ({contacts.length})</h3>
        {contacts.length > 0 && (
          <>
            <span>{verified} verified</span>
            <button type="button" onClick={() => download(contacts)}>Export CSV</button>
          </>
        )}
      </div>
      {contacts.length ? (
        <ul>
          {contacts.map((contact, i) => (
            <ContactCard
              key={contact.email + '-' + i}
              contact={contact}
              message={feedback?.index === i ? feedback.text : ''}
              onCopy={() => copy(i, contact.email)}
            />
          ))}
        </ul>
      ) : <p>No email contacts found.</p>}
    </section>
  )
}
