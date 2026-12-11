import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  CALENDAR_SIGN_IN_MESSAGE,
  REGISTER_SIGN_IN_MESSAGE,
  allowCalendarAction,
  allowRegisterAction,
} from './calendarAccess.js'

function fakeClick() {
  return {
    prevented: false,
    preventDefault() {
      this.prevented = true
    },
  }
}

test('signed in users can use calendar actions', () => {
  const click = fakeClick()
  const prompts = []

  const allowed = allowCalendarAction({ id: 1 }, click, (message) => prompts.push(message))

  assert.equal(allowed, true)
  assert.equal(click.prevented, false)
  assert.deepEqual(prompts, [])
})

test('signed out users get the sign in prompt instead', () => {
  const click = fakeClick()
  const prompts = []

  const allowed = allowCalendarAction(null, click, (message) => prompts.push(message))

  assert.equal(allowed, false)
  assert.equal(click.prevented, true)
  assert.deepEqual(prompts, [CALENDAR_SIGN_IN_MESSAGE])
})

test('works when there is no click event', () => {
  const prompts = []

  const allowed = allowCalendarAction(null, undefined, (message) => prompts.push(message))

  assert.equal(allowed, false)
  assert.equal(prompts.length, 1)
})

test('signed in users can open the registration form', () => {
  const click = fakeClick()
  const prompts = []

  const allowed = allowRegisterAction({ id: 1 }, click, (message) => prompts.push(message))

  assert.equal(allowed, true)
  assert.equal(click.prevented, false)
  assert.deepEqual(prompts, [])
})

test('signed out users are asked to sign in before registering', () => {
  const click = fakeClick()
  const prompts = []

  const allowed = allowRegisterAction(null, click, (message) => prompts.push(message))

  assert.equal(allowed, false)
  assert.equal(click.prevented, true)
  assert.deepEqual(prompts, [REGISTER_SIGN_IN_MESSAGE])
})
