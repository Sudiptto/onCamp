import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server
let DateEventsSidebar

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom' })
  ;({ default: DateEventsSidebar } = await server.ssrLoadModule('/src/components/DateEventsSidebar.jsx'))
})

after(async () => {
  await server?.close()
})

function render(props = {}) {
  return renderToStaticMarkup(React.createElement(DateEventsSidebar, {
    date: '2026-12-03',
    events: [],
    now: new Date('2026-12-02T12:00:00'),
    onOpen() {},
    ...props,
  }))
}

test('selected date displays every event, including more than two', () => {
  const events = [1, 2, 3].map((id) => ({
    event_id: String(id),
    event_name: `Event ${id}`,
    club_name: 'Campus Club',
    date: '2026-12-03',
    start_time: '17:00',
  }))
  const html = render({ events })
  assert.match(html, /Events on Thursday, December 3/)
  assert.match(html, /aria-label="3 events"/)
  for (const event of events) assert.ok(html.includes(event.event_name))
})

test('empty, loading and error states are distinct', () => {
  assert.match(render(), /No events on this date/)
  assert.match(render({ loading: true }), /Loading events/)
  const failed = render({ error: 'Could not load events.' })
  assert.match(failed, /Could not load events/)
  assert.doesNotMatch(failed, /No events on this date/)
})

test('empty day offers the nearest event days on each side', () => {
  const html = render({ neighbors: { prev: '2026-12-02', next: '2026-12-09' }, onJump() {} })
  assert.match(html, /No events on this date/)
  assert.match(html, /Wed, Dec 2/)
  assert.match(html, /Wed, Dec 9/)
})

test('empty day with no other event days shows no jump buttons', () => {
  const html = render({ neighbors: { prev: null, next: null }, onJump() {} })
  assert.doesNotMatch(html, /sidebar-jumps/)
})

test('empty day explains hidden events to logged-out visitors', () => {
  const html = render({ lockedCount: 2, onSignIn() {} })
  assert.match(html, /2 events are locked on this day/)
  assert.match(html, /Sign up free to see them/)
  assert.doesNotMatch(html, /No events on this date/)
  assert.match(render({ lockedCount: 1, onSignIn() {} }), /1 event is locked on this day/)
})

test('empty label can explain that filters hid the events', () => {
  assert.match(render({ emptyLabel: 'No events on this date match your filters.' }), /match your filters/)
})

test('days with events skip the empty-state extras but keep the back button', () => {
  const events = [{ event_id: '1', event_name: 'Only one', club_name: 'Club', date: '2026-12-03', start_time: '17:00' }]
  const html = render({
    events,
    neighbors: { prev: '2026-12-02', next: null },
    lockedCount: 3,
    onJump() {},
    onSignIn() {},
    onBackToCalendar() {},
  })
  assert.doesNotMatch(html, /sidebar-jumps/)
  assert.doesNotMatch(html, /later events? (is|are) hidden/)
  assert.match(html, /Back to calendar/)
})

test('loading and error states hide the empty-state extras', () => {
  const extras = { neighbors: { prev: '2026-12-02', next: null }, lockedCount: 2, onJump() {}, onSignIn() {} }
  assert.doesNotMatch(render({ ...extras, loading: true }), /sidebar-jumps|later events? (is|are) hidden/)
  assert.doesNotMatch(render({ ...extras, error: 'Nope.' }), /sidebar-jumps|later events? (is|are) hidden/)
})
