import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server
let EventTile
let EventDetail
let SavedEventsPanel

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom' })
  ;({ default: EventTile } = await server.ssrLoadModule('/src/components/EventTile.jsx'))
  ;({ default: EventDetail } = await server.ssrLoadModule('/src/components/EventDetail.jsx'))
  ;({ default: SavedEventsPanel } = await server.ssrLoadModule('/src/components/SavedEventsPanel.jsx'))
})

after(async () => {
  await server?.close()
})

const NOW = new Date('2026-12-02T12:00:00')

const event = (overrides = {}) => ({
  id: 7,
  event_id: 'post:7',
  club_id: 1,
  club_name: 'Campus Club',
  club_link: 'https://www.instagram.com/campusclub/',
  club_pfp: null,
  event_name: 'Cultural Night',
  event_link: 'https://forms.gle/signup',
  free_food: false,
  date: '2026-12-04',
  start_time: '18:00',
  end_time: null,
  location: 'HW 416',
  post_link: 'https://www.instagram.com/p/original/',
  status: 'active',
  status_note: null,
  ...overrides,
})

const cancelled = (overrides = {}) => event({
  status: 'cancelled',
  status_note: 'The club posted that this event is cancelled. https://www.instagram.com/p/newer/',
  ...overrides,
})

const tile = (props) => renderToStaticMarkup(React.createElement(EventTile, { event: event(), now: NOW, onOpen() {}, ...props }))

const detail = (props) => renderToStaticMarkup(React.createElement(EventDetail, {
  event: event(),
  now: NOW,
  saved: false,
  related: [],
  onClose() {},
  onToggleSave() {},
  onCalendarAction() {},
  onOpen() {},
  ...props,
}))

test('an active tile has no status pill', () => {
  assert.ok(!tile().includes('status-pill'))
})

test('a cancelled tile says so in words and is not shown as starting soon', () => {
  const html = tile({ event: cancelled({ date: '2026-12-02', start_time: '12:30' }) })
  assert.match(html, /class="tile is-cancelled"/)
  assert.match(html, /status-pill is-cancelled">Cancelled</)
  assert.ok(!html.includes('is-soon'))
})

test('a tile that needs checking and one that changed each get their own pill', () => {
  assert.match(tile({ event: event({ status: 'needs_confirmation' }) }), /status-pill is-check">Check details</)
  assert.match(tile({ event: event({ status: 'changed' }) }), /status-pill is-changed">Updated</)
})

test('a cancelled event shows the notice and the club\'s post, with nothing to add or sign up for', () => {
  const html = detail({ event: cancelled() })
  assert.match(html, /event-notice is-cancelled/)
  assert.match(html, /href="https:\/\/www\.instagram\.com\/p\/newer\/"/)
  for (const gone of ['Add to Google Calendar', 'Download .ics', 'Register', '>Save<']) {
    assert.ok(!html.includes(gone), gone)
  }
})

test('a cancelled event that was saved can still be unsaved', () => {
  const html = detail({ event: cancelled(), saved: true })
  assert.match(html, /aria-pressed="true"/)
  assert.ok(!html.includes('Add to Google Calendar'))
})

test('an event that may have changed keeps its buttons and shows the notice', () => {
  const html = detail({ event: event({ status: 'needs_confirmation', status_note: 'The club may have changed this. Check their post.' }) })
  assert.match(html, /event-notice is-check/)
  assert.ok(html.includes('Add to Google Calendar') && html.includes('Download .ics'))
})

test('every event that is still on says to verify with Instagram, a cancelled one does not', () => {
  for (const status of ['active', 'changed', 'needs_confirmation']) {
    assert.match(detail({ event: event({ status }) }), /Plans can change last minute\. Verify with the club&#x27;s Instagram page/)
  }
  assert.ok(!detail({ event: cancelled() }).includes('Plans can change'))
})

test('a change shows the old and new details and links the post that said so', () => {
  const html = detail({ event: event({
    status: 'changed',
    status_note: 'This event has changed. Date: Fri, Dec 4 → Sat, Dec 5. Location: HW 416 → HN 118. https://www.instagram.com/p/newer/',
  }) })
  assert.match(html, /This event has changed\. Date: Fri, Dec 4 → Sat, Dec 5\. Location: HW 416 → HN 118\./)
  assert.match(html, /href="https:\/\/www\.instagram\.com\/p\/newer\/"/)
})

test('the saved panel names the status next to the date', () => {
  const html = renderToStaticMarkup(React.createElement(SavedEventsPanel, {
    events: [cancelled()],
    loading: false,
    error: false,
    onOpen() {},
    onViewAll() {},
  }))
  assert.match(html, /status-text is-cancelled">Cancelled</)
})
