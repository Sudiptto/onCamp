import assert from 'node:assert/strict'
import test from 'node:test'

import { lockedForDate, neighborDates, pillText } from './dateJump.js'

test('pill text counts events and names the day', () => {
  assert.equal(pillText(3, 'Fri, Dec 4'), '3 events · Fri, Dec 4')
  assert.equal(pillText(1, 'Fri, Dec 4'), '1 event · Fri, Dec 4')
  assert.equal(pillText(0, 'Fri, Dec 4'), 'No events · Fri, Dec 4')
})

test('neighborDates finds the closest event days on each side', () => {
  const dates = ['2026-12-02', '2026-12-04', '2026-12-09', '2026-12-10']
  assert.deepEqual(neighborDates(dates, '2026-12-06'), { prev: '2026-12-04', next: '2026-12-09' })
})

test('neighborDates ignores the selected day itself and handles the ends', () => {
  const dates = ['2026-12-02', '2026-12-04']
  assert.deepEqual(neighborDates(dates, '2026-12-04'), { prev: '2026-12-02', next: null })
  assert.deepEqual(neighborDates(dates, '2026-12-01'), { prev: null, next: '2026-12-02' })
  assert.deepEqual(neighborDates([], '2026-12-01'), { prev: null, next: null })
})

test('neighborDates crosses month and year boundaries', () => {
  assert.deepEqual(neighborDates(['2026-12-31', '2027-01-02'], '2027-01-01'), { prev: '2026-12-31', next: '2027-01-02' })
})

test('lockedForDate only reports hidden events after the last visible one', () => {
  const payload = { limited: true, locked_count: 2 }
  const visible = [{ date: '2026-12-04' }, { date: '2026-12-10' }]
  assert.equal(lockedForDate(payload, visible, '2026-12-15'), 2)
  assert.equal(lockedForDate(payload, visible, '2026-12-05'), 0)
  assert.equal(lockedForDate(payload, [], '2026-12-05'), 2)
})

test('lockedForDate uses the per-day counts when the server sends them', () => {
  const payload = { limited: true, locked_count: 5, locked_dates: { '2026-12-04': 3, '2026-12-05': 2 } }
  assert.equal(lockedForDate(payload, [], '2026-12-04'), 3)
  assert.equal(lockedForDate(payload, [], '2026-12-06'), 0)
})

test('lockedForDate is zero for signed-in or unlimited payloads', () => {
  assert.equal(lockedForDate({ limited: false, locked_count: 0 }, [], '2026-12-15'), 0)
  assert.equal(lockedForDate(null, [], '2026-12-15'), 0)
})
