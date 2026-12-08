import assert from 'node:assert/strict'
import test from 'node:test'

import { captureSource, cleanSource, getSource } from './source.js'

function fakeStorage() {
  const data = new Map()
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v) }
}

test('cleanSource accepts short lowercase labels only', () => {
  assert.equal(cleanSource('Poster'), 'poster')
  assert.equal(cleanSource(' board_2 '), 'board_2')
  assert.equal(cleanSource('a b'), null)
  assert.equal(cleanSource('x'.repeat(33)), null)
  assert.equal(cleanSource('<script>'), null)
  assert.equal(cleanSource(null), null)
})

test('first ?src= label wins and later ones are ignored', () => {
  const storage = fakeStorage()
  captureSource('?src=poster', storage)
  captureSource('?src=board', storage)
  assert.equal(getSource(storage), 'poster')
})

test('no label or bad label stores nothing', () => {
  const storage = fakeStorage()
  captureSource('', storage)
  captureSource('?src=bad label!', storage)
  assert.equal(getSource(storage), null)
})

test('blocked storage does not throw', () => {
  const broken = { getItem() { throw new Error('blocked') }, setItem() { throw new Error('blocked') } }
  captureSource('?src=poster', broken)
  assert.equal(getSource(broken), null)
})

test('blocked localStorage access does not throw', () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() { throw new Error('blocked') },
  })
  try {
    assert.doesNotThrow(() => captureSource('?src=poster'))
    assert.equal(getSource(), null)
  } finally {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  }
})
