import assert from 'node:assert/strict'
import test from 'node:test'

import { clubs, events } from './mockData.js'
import { createMockRequest } from './mockRoutes.js'

function setup() {
  const values = new Map()
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  }
  return createMockRequest({ storage, now: () => new Date('2026-11-29T20:00:00Z') })
}

test('preview serves the club snapshot and limits visitors like the calendar API', async () => {
  const request = setup()
  const directory = await (await request('/api/clubs')).json()
  assert.deepEqual(directory.clubs, clubs)
  const all = await (await request('/api/events')).json()
  assert.ok(all.events.length > 0)
  assert.ok(all.events.every((event) => event.date <= '2026-12-06'))
  assert.equal(all.count, all.events.length)
  assert.ok(all.locked_count > 0)
  assert.equal((await request('/api/events/archive')).status, 401)
  assert.equal((await request('/api/events/filter?range=bad')).status, 400)
  assert.equal((await request('/api/events/filter?club_id=-1')).status, 400)
})

test('local sign-in unlocks filtered and archived events and saved events persist', async () => {
  const request = setup()
  await request('/api/auth/google', { method: 'POST' })
  assert.equal((await (await request('/api/auth/me')).json()).user.email, 'preview@example.com')
  const all = await (await request('/api/events')).json()
  assert.equal(all.limited, false)
  const event = all.events[0]
  const filtered = await (await request(`/api/events/filter?range=2w&club_id=${event.club_id}`)).json()
  assert.ok(filtered.events.some((item) => item.event_id === event.event_id))
  assert.ok(filtered.events.every((item) => item.club_id === event.club_id && item.date <= '2026-12-13'))
  const archive = await (await request('/api/events/archive')).json()
  assert.ok(archive.events.some((item) => item.id === null))
  assert.ok(archive.events.some((item) => item.event_id === event.event_id))

  const options = { method: 'POST', body: JSON.stringify({ event_id: event.id }) }
  assert.equal((await request('/api/saved-events', options)).status, 201)
  assert.equal((await request('/api/saved-events', options)).status, 200)
  assert.deepEqual((await (await request('/api/saved-events')).json()).saved_events[0].calendar, event)
  assert.equal((await request(`/api/saved-events/${event.id}`, { method: 'DELETE' })).status, 204)
  assert.equal((await (await request('/api/saved-events')).json()).count, 0)
  await request('/api/auth/logout', { method: 'POST' })
  assert.equal((await request('/api/saved-events')).status, 401)
  assert.equal((await (await request('/api/auth/me')).json()).user, null)
})

test('preview uses fixed snapshot dates and rejects missing saved events and routes', async () => {
  const request = setup()
  await request('/api/auth/google', { method: 'POST' })
  const all = await (await request('/api/events')).json()
  assert.ok(all.events.every((event) => events.some((source) => source.event_id === event.event_id && source.date === event.date)))
  assert.equal((await request('/api/saved-events', { method: 'POST', body: '{"event_id":999999}' })).status, 404)
  assert.equal((await request('/api/unknown')).status, 404)
})
