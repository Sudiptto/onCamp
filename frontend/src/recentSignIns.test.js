import assert from 'node:assert/strict'
import test from 'node:test'

import { recentSignInsText } from './recentSignIns.js'

const formatCount = (n) => (n >= 1000 ? `${n / 1000}K+` : `${n}+`)

test('pill text uses "people" and the rounded count', () => {
  assert.equal(recentSignInsText(80, formatCount), '80+ people signed in recently')
  assert.equal(recentSignInsText(1200, formatCount), '1.2K+ people signed in recently')
})
