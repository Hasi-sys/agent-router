import test from 'node:test'
import assert from 'node:assert/strict'
import { splitResults, contactCsv } from '../src/contactData.ts'

const email = 'qa@example.com'
const sample = { email, first_name: 'Jill', last_name: 'Lee', position: 'VP',
  confidence: 99, verification: { status: 'valid', date: '2026-12-01' } }
const read = item => splitResults({ verified_emails: [item] }).contacts[0]

test('new and saved Hunter records', () => {
  const c = read(sample)
  assert.equal(c.name, 'Jill Lee')
  assert.equal(c.title, 'VP')
  assert.equal(c.date, '2026-12-01')
  assert.equal(c.verified, true)
  assert.equal(c.confidence, 99)
})
test('confidence and collection name do not imply verification', () => {
  assert.equal(read({ email, confidence: 100 }).verified, false)
  assert.equal(read({ ...sample, email_verified: false }).verified, false)
  assert.equal(read({ email, email_verified: true, verification: { status: 'invalid' } }).verified, false)
  assert.equal(read({ email, email_verified: true }).verified, true)
})
test('missing and invalid scores stay unknown, zero remains zero', () => {
  for (const confidence of [undefined, -1, 101, NaN, '90']) {
    assert.equal(read({ email, confidence }).confidence, null)
  }
  assert.equal(read({ email, confidence: 0 }).confidence, 0)
})
test('profile links only target LinkedIn over HTTPS', () => {
  for (const linkedin of ['javascript:alert(1)', 'https://linkedin.com.evil.test/in/a',
    'https://me@linkedin.com/in/a', 'http://linkedin.com/in/a']) {
    assert.equal(read({ email, linkedin }).linkedin, '')
  }
  const profile = 'https://www.linkedin.com/in/qa'
  assert.equal(read({ email, linkedin: profile + '?test=1' }).linkedin, profile)
})
test('unrecognized fields and incomplete rows survive', () => {
  const data = { organization: 'Example', contacts: [null, {}, email] }
  const result = splitResults(data)
  assert.equal(result.contacts.length, 1)
  assert.deepEqual(result.other, [['organization', 'Example'], ['contacts', [null, {}]]])
  assert.equal(data.contacts.length, 3)
  assert.equal(splitResults({ emails: [] }).hasList, true)
  assert.equal(splitResults({}).hasList, false)
})
test('CSV escapes quotes and commas, preserves Unicode and guards formula prefixes', () => {
  const csv = contactCsv([read({ ...sample, name: '=1+1', title: 'unused', position: 'VP, "Équipe"' })])
  assert.ok(csv.includes("'=1+1"))
  assert.ok(csv.includes('"VP, ""Équipe"""'))
  assert.equal(csv.split('\r\n').length, 3)
})
