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
