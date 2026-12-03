import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server
let SavedEventsPanel

before(async () => {
  server = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
  ;({ default: SavedEventsPanel } = await server.ssrLoadModule('/src/components/SavedEventsPanel.jsx'))
})

after(async () => {
  await server?.close()
})

function render(props) {
  return renderToStaticMarkup(React.createElement(SavedEventsPanel, {
    events: [],
    loading: false,
    error: false,
    onOpen() {},
    onViewAll() {},
    ...props,
  }))
}

test('saved panel previews the earliest three events and offers the full list', () => {
  const events = [4, 2, 1, 3].map((day) => ({
    event_id: String(day),
    event_name: `Event ${day}`,
    club_name: 'Campus Club',
    date: `2026-12-0${day}`,
  }))
  const html = render({ events })

  assert.match(html, /4 saved/)
  assert.match(html, /View all saved/)
  assert.match(html, /Export saved events \(.ics\)/)
  assert.match(html, /import into Google Calendar/)
  assert.ok(html.indexOf('Event 1') < html.indexOf('Event 2'))
  assert.ok(html.indexOf('Event 2') < html.indexOf('Event 3'))
  assert.doesNotMatch(html, /Event 4/)
})

test('saved panel distinguishes loading, empty and failed lists', () => {
  assert.match(render({ loading: true }), /Loading saved events/)
  assert.match(render({}), /Save an event to find it here later/)
  const failed = render({ error: true })
  assert.match(failed, /Saved events unavailable/)
  assert.doesNotMatch(failed, /Save an event to find it here later/)
})
