import assert from 'node:assert/strict'
import test from 'node:test'

import { foodThisWeek, foodToday, hookCopy, weekCopy, weekQualifies } from './foodToday.js'

const at = (hhmm) => new Date(`2026-12-15T${hhmm}:00`)
const food = (over = {}) => ({
  event_id: 'post:1',
  event_name: 'Pizza Night',
  location: 'HW 416',
  date: '2026-12-15',
  start_time: '17:00',
  end_time: '19:00',
  free_food: true,
  ...over,
})

test('lunchtime: a 5 PM free food event shows with its start and end', () => {
  const rows = foodToday([food()], [], at('12:00'))
  assert.equal(rows.length, 1)
  assert.equal(rows[0].time, '5 PM – 7 PM')
  assert.equal(rows[0].live, false)
  assert.equal(hookCopy(rows).title, 'Free food at 5 PM, but you find out at 7 PM')
})

test('mid-event it still uses the real times, and after the end it is gone', () => {
  assert.equal(foodToday([food()], [], at('18:00'))[0].live, true)
  assert.equal(hookCopy(foodToday([food()], [], at('18:00'))).title, 'Free food at 5 PM, but you find out at 7 PM')
  assert.equal(foodToday([food()], [], at('19:00')).length, 0)
})

test('skips other days, non-food and date-only posts', () => {
  const rows = foodToday([
    food({ date: '2026-12-16' }),
    food({ free_food: false }),
    food({ start_time: '00:00', end_time: '' }),
  ], [], at('12:00'))
  assert.equal(rows.length, 0)
})

test('no end time: assumed to run 3 hours', () => {
  const event = food({ end_time: '' })
  assert.equal(foodToday([event], [], at('19:59')).length, 1)
  assert.equal(foodToday([event], [], at('20:00')).length, 0)
})

test('locked placeholders count but never expose a name or place', () => {
  const rows = foodToday([], [{ date: '2026-12-15', start_time: '17:00', free_food: true }], at('12:00'))
  assert.equal(rows.length, 1)
  assert.equal(rows[0].locked, true)
  assert.equal(rows[0].name, '')
  assert.equal(rows[0].location, '')
})

test('rows are sorted by start and the hook uses the next one', () => {
  const events = ['20:00', '17:30', '18:00'].map((start_time, i) =>
    food({ event_id: `post:${i}`, start_time, end_time: '' }))
  const rows = foodToday(events, [], at('12:00'))
  assert.deepEqual(rows.map((r) => r.time), ['5:30 PM', '6 PM', '8 PM'])
  assert.equal(hookCopy(rows).title, 'Free food at 5:30 PM, but you find out at 7:30 PM')
})

test('no food today falls back to the generic hook', () => {
  assert.equal(hookCopy([]).title, 'Free food at 2 PM, but you find out at 4 PM')
})

const even = new Date('2026-12-16T12:00:00')

test('week: counts free food over the next 7 days incl. locked ones, with the date range', () => {
  const events = [
    food({ date: '2026-12-15' }), food({ date: '2026-12-17' }), food({ date: '2026-12-21' }),
    food({ date: '2026-12-22' }), food({ date: '2026-12-23' }), food({ date: '2026-12-16', free_food: false }),
  ]
  const locked = [{ date: '2026-12-18', start_time: '12:00', free_food: true }]
  const week = foodThisWeek(events, locked, even)
  assert.equal(week.count, 4)
  assert.equal(week.range, 'Dec 16, 2026 – Dec 22, 2026')
  const copy = weekCopy(week)
  assert.equal(copy.title, '4 free food events this week (Dec 16, 2026 – Dec 22, 2026)')
  assert.equal(copy.body, 'Sign in to check it out now!')
  assert.equal(copy.cta, 'Sign in to check it out')
})

test('week pop-up needs more than 2 free food events', () => {
  assert.equal(weekQualifies({ count: 2, range: 'x' }), false)
  assert.equal(weekQualifies({ count: 3, range: 'x' }), true)
  assert.equal(foodThisWeek([food(), food({ date: '2026-12-17' })], [], even).count, 1)
})
