import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server
let EventTile
let DateEventsSidebar

before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: 'custom' })
  ;({ default: EventTile } = await server.ssrLoadModule('/src/components/EventTile.jsx'))
  ;({ default: DateEventsSidebar } = await server.ssrLoadModule('/src/components/DateEventsSidebar.jsx'))
})

after(async () => {
  await server?.close()
})

const NOW = new Date('2026-12-02T12:00:00')
const EVENT = {
  id: 7,
  event_id: 'post:7',
  event_name: 'Open Mic',
  club_name: 'Campus Club',
  date: '2026-12-03',
  start_time: '17:00',
  location: 'HW 416',
}

function tile(props = {}) {
  return renderToStaticMarkup(React.createElement(EventTile, { event: EVENT, now: NOW, onOpen() {}, ...props }))
}

test('a tile with no save handler has no bookmark and stays one button', () => {
  const html = tile()
  assert.doesNotMatch(html, /tile-save/)
  assert.equal((html.match(/<button/g) || []).length, 1)
})

test('an unsaved tile offers to save, and the bookmark is not inside the tile button', () => {
  const html = tile({ onToggleSave() {} })
  assert.match(html, /aria-label="Save Open Mic"/)
  assert.match(html, /aria-pressed="false"/)
  assert.match(html, /<\/button><button[^>]*class="tile-save"/)
})

test('a saved tile says so and offers to remove it', () => {
  const html = tile({ saved: true, onToggleSave() {} })
  assert.match(html, /aria-label="Remove Open Mic from saved"/)
  assert.match(html, /aria-pressed="true"/)
  assert.match(html, /class="tile-save is-saved"/)
})

test('an event that cannot be saved has no bookmark', () => {
  const html = tile({ event: { ...EVENT, id: null }, onToggleSave() {} })
  assert.doesNotMatch(html, /tile-save/)
})

test('the day sidebar passes the saved state to its tiles', () => {
  const html = renderToStaticMarkup(React.createElement(DateEventsSidebar, {
    date: '2026-12-03',
    events: [EVENT],
    now: NOW,
    onOpen() {},
    savedIds: new Set(['post:7']),
    onToggleSave() {},
  }))
  assert.match(html, /aria-label="Remove Open Mic from saved"/)
})

test('a cancelled tile cannot be newly saved', () => {
  const html = tile({ event: { ...EVENT, status: 'cancelled' }, onToggleSave() {} })
  assert.match(html, /class="tile is-cancelled"/)
  assert.doesNotMatch(html, /tile-save/)
})

test('a cancelled tile that was saved can still be removed', () => {
  const html = tile({ event: { ...EVENT, status: 'cancelled' }, saved: true, onToggleSave() {} })
  assert.match(html, /aria-label="Remove Open Mic from saved"/)
  assert.match(html, /class="tile is-cancelled has-save"/)
})

test('a tile that needs checking still has its bookmark', () => {
  const html = tile({ event: { ...EVENT, status: 'needs_confirmation', status_note: 'Check their post.' }, onToggleSave() {} })
  assert.match(html, /status-pill/)
  assert.match(html, /tile-save/)
})

test('a changed tile still has its bookmark', () => {
  const html = tile({ event: { ...EVENT, status: 'changed', status_note: 'The club posted a change.' }, onToggleSave() {} })
  assert.match(html, /status-pill/)
  assert.match(html, /tile-save/)
})
