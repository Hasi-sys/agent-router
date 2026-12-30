type Fields = Record<string, unknown>

function record(value: unknown): value is Fields {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function text(value: unknown) {
  return typeof value === 'string' ? value.trim() : ''
}

function profile(value: unknown) {
  try {
    const url = new URL(text(value))
    if (url.protocol === 'https:' && !url.username && !url.password &&
        !url.port && /^(?:[a-z]{2}\.|www\.)?linkedin\.com$/.test(url.hostname) &&
        /^\/in\/[^/]+\/?$/.test(url.pathname)) {
      return url.origin + url.pathname
    }
  } catch {
    return ''
  }
  return ''
}

function normalize(entry: unknown) {
  const item: Fields = record(entry) ? entry : { email: entry }
  const email = text(item.email) || text(item.value)
  if (!/^[^\s@]+@[^\s@]+$/.test(email)) return null
  const verification = record(item.verification) ? item.verification : {}
  const status = text(verification.status).toLowerCase()
  const verified = item.email_verified !== false &&
    (status ? status === 'valid' : item.email_verified === true)
  const score = item.confidence
  return {
    email,
    name: text(item.name) || text(item.full_name) ||
      [text(item.first_name), text(item.last_name)].filter(Boolean).join(' '),
    title: text(item.position) || text(item.title) || text(item.job_title),
    department: text(item.department),
    seniority: text(item.seniority),
    type: text(item.type),
    verified,
    date: text(verification.date),
    status: verified ? 'Verified' : status === 'invalid' ? 'Invalid' : 'Unverified',
    confidence: typeof score === 'number' && score >= 0 && score <= 100 ? score : null,
    linkedin: profile(item.linkedin) || profile(item.linkedin_url),
  }
}

export type Contact = NonNullable<ReturnType<typeof normalize>>

export function splitResults(data: Fields) {
  const contacts: Contact[] = []
  const other: [string, unknown][] = []
  let hasList = false
  for (const [key, value] of Object.entries(data)) {
    if (!['verified_emails', 'emails', 'contacts'].includes(key) || !Array.isArray(value)) {
      other.push([key, value])
      continue
    }
    hasList = true
    const remaining: unknown[] = []
    for (const item of value) {
      const contact = normalize(item)
      if (contact) contacts.push(contact)
      else remaining.push(item)
    }
    if (remaining.length) other.push([key, remaining])
  }
  return { contacts, other, hasList }
}

function cell(value: string | number | null) {
  const raw = String(value ?? '')
  const safe = /^[\s\u200b]*[=+@-]/u.test(raw) ? "'" + raw : raw
  return '"' + safe.replaceAll('"', '""') + '"'
}

export function contactCsv(contacts: Contact[]) {
  const rows = [
    ['Name', 'Email', 'Title', 'Department', 'Seniority', 'Type',
      'Verification', 'Verification date', 'Confidence (%)', 'LinkedIn'],
    ...contacts.map(c => [c.name, c.email, c.title, c.department, c.seniority,
      c.type, c.status, c.date, c.confidence, c.linkedin]),
  ]
  return '\uFEFF' + rows.map(row => row.map(cell).join(',')).join('\r\n') + '\r\n'
}
