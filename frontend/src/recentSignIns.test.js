import assert from 'node:assert/strict'
import test from 'node:test'

import {
  markRecentBannerShown, markRecentShown, recentBannerShownToday, recentShownThisVisit, recentSignInsText,
} from './recentSignIns.js'

const formatCount = (n) => (n >= 1000 ? `${n / 1000}K+` : `${n}+`)

// Fake browser storage, since Node has none.
function fakeSession() {
  const data = {}
  return { getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v) } }
}

test('pill text uses "people" and the rounded count', () => {
  assert.equal(recentSignInsText(80, formatCount), '80+ people signed in recently')
  assert.equal(recentSignInsText(1200, formatCount), '1.2K+ people signed in recently')
})

test('the pill shows once per visit, then stays quiet until the next visit', () => {
  globalThis.window = { sessionStorage: fakeSession() }
  assert.equal(recentShownThisVisit(), false)
  markRecentShown()
  assert.equal(recentShownThisVisit(), true)
  // new tab, new session
  globalThis.window = { sessionStorage: fakeSession() }
  assert.equal(recentShownThisVisit(), false)
})

test('blocked session storage does not throw and just shows the pill', () => {
  const blocked = { getItem: () => { throw new Error('blocked') }, setItem: () => { throw new Error('blocked') } }
  globalThis.window = { sessionStorage: blocked }
  assert.equal(recentShownThisVisit(), false)
  assert.doesNotThrow(() => markRecentShown())
})

test('the banner shows once a day: today is marked, tomorrow is a fresh day', () => {
  globalThis.window = { localStorage: fakeSession() }
  assert.equal(recentBannerShownToday('2026-12-16'), false)
  markRecentBannerShown('2026-12-16')
  assert.equal(recentBannerShownToday('2026-12-16'), true)
  assert.equal(recentBannerShownToday('2026-12-17'), false)
})

test('blocked local storage does not throw and just shows the banner', () => {
  const blocked = { getItem: () => { throw new Error('blocked') }, setItem: () => { throw new Error('blocked') } }
  globalThis.window = { localStorage: blocked }
  assert.equal(recentBannerShownToday('2026-12-16'), false)
  assert.doesNotThrow(() => markRecentBannerShown('2026-12-16'))
})
