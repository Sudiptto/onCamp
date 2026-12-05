import assert from 'node:assert/strict'
import test from 'node:test'

import { eventNotice, isCancelled } from './eventStatus.js'

const event = (overrides = {}) => ({
  event_id: 'post:1',
  status: 'active',
  status_note: null,
  post_link: 'https://www.instagram.com/p/original/',
  ...overrides,
})

test('an active event, or one from before statuses existed, has no notice', () => {
  assert.equal(eventNotice(event()), null)
  assert.equal(eventNotice({ event_id: 'post:2' }), null)
  assert.equal(eventNotice(null), null)
})

test('a status we do not know about shows nothing, even one named like an object property', () => {
  assert.equal(eventNotice(event({ status: 'postponed' })), null)
  assert.equal(eventNotice(event({ status: 'constructor' })), null)
})

test('the link at the end of the note becomes the link and leaves the text', () => {
  const notice = eventNotice(event({
    status: 'needs_confirmation',
    status_note: 'The club may have changed or cancelled this. Check their post. https://www.instagram.com/p/newer/',
  }))
  assert.deepEqual(notice, {
    status: 'needs_confirmation',
    tone: 'check',
    label: 'Check details',
    text: 'The club may have changed or cancelled this. Check their post.',
    url: 'https://www.instagram.com/p/newer/',
  })
})

test('with no link in the note it falls back to the original post', () => {
  const notice = eventNotice(event({ status: 'changed', status_note: 'The club posted a change.' }))
  assert.equal(notice.url, 'https://www.instagram.com/p/original/')
  assert.equal(notice.text, 'The club posted a change.')
})

test('a missing note falls back to plain wording for each status', () => {
  assert.match(eventNotice(event({ status: 'cancelled' })).text, /cancelled/)
  assert.match(eventNotice(event({ status: 'needs_confirmation' })).text, /Check their post/)
  assert.match(eventNotice(event({ status: 'changed' })).text, /change/)
})

test('a link that is not http or https is never passed on', () => {
  const notice = eventNotice(event({ status: 'cancelled', status_note: 'Cancelled. javascript:alert(1)', post_link: 'javascript:alert(1)' }))
  assert.equal(notice.url, undefined)
})

test('only cancelled counts as cancelled', () => {
  assert.equal(isCancelled(event({ status: 'cancelled' })), true)
  for (const status of ['active', 'changed', 'needs_confirmation', undefined]) {
    assert.equal(isCancelled(event({ status })), false)
  }
})
