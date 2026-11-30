import assert from 'node:assert/strict'
import { test } from 'node:test'

import { safeHttpUrl } from './links.js'

test('keeps http and https links', () => {
  assert.equal(safeHttpUrl('https://www.instagram.com/p/abc/'), 'https://www.instagram.com/p/abc/')
  assert.equal(safeHttpUrl('http://forms.gle/x'), 'http://forms.gle/x')
})

test('drops script and other schemes', () => {
  assert.equal(safeHttpUrl('javascript:alert(1)'), undefined)
  assert.equal(safeHttpUrl(' JavaScript:alert(1)'), undefined)
  assert.equal(safeHttpUrl('data:text/html,<script>alert(1)</script>'), undefined)
  assert.equal(safeHttpUrl('vbscript:msgbox(1)'), undefined)
})

test('drops empty and malformed values', () => {
  assert.equal(safeHttpUrl(''), undefined)
  assert.equal(safeHttpUrl(null), undefined)
  assert.equal(safeHttpUrl('not a url'), undefined)
})
