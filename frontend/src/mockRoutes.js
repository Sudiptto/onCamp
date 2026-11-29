import { clubs, events } from './mockData.js'

const SESSION_KEY = 'oncamp-preview-session'
const SAVED_KEY = 'oncamp-preview-saved'
const RANGES = { '1w': 7, '2w': 14, '1m': 30, semester: 120, all: null }
const USER = { id: 1, name: 'UI Preview', email: 'preview@example.com', created_at: null }

function campusClock(now) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/New_York',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(now)
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]))
  const date = `${values.year}-${values.month}-${values.day}`
  return { date, datetime: `${date}T${values.hour}:${values.minute}:${values.second}` }
}

function addDays(date, days) {
  const result = new Date(`${date}T00:00:00Z`)
  result.setUTCDate(result.getUTCDate() + days)
  return result.toISOString().slice(0, 10)
}

function calendarEvent({ _archived, _end_datetime, ...event }) {
  return event
}

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

export function createMockRequest({ storage, now = () => new Date() }) {
  return async function mockRequest(path, options = {}) {
    const url = new URL(path, 'http://localhost')
    const method = options.method || 'GET'
    const signedIn = storage.getItem(SESSION_KEY) === 'true'
    const clock = campusClock(now())
    const upcoming = events.filter((event) => !event._archived && (
      event._end_datetime ? event._end_datetime > clock.datetime : event.date >= clock.date
    ))

    if (method === 'GET' && url.pathname === '/api/auth/csrf') return json({ csrf_token: 'local-preview' })
    if (method === 'GET' && url.pathname === '/api/auth/me') return json({ user: signedIn ? USER : null })
    if (method === 'POST' && url.pathname === '/api/auth/google') {
      storage.setItem(SESSION_KEY, 'true')
      return json({ user: USER, csrf_token: 'local-preview', created: false })
    }
    if (method === 'POST' && url.pathname === '/api/auth/logout') {
      storage.removeItem(SESSION_KEY)
      return json({ user: null, csrf_token: 'local-preview' })
    }
    if (method === 'GET' && url.pathname === '/api/clubs') return json({ clubs })
    if (method === 'GET' && url.pathname === '/api/stats') {
      return json({
        clubs: clubs.length,
        upcoming_events: events.filter((event) => !event._archived && event.start_datetime >= clock.datetime).length,
        users_milestone: null,
      })
    }
    if (method === 'GET' && ['/api/events', '/api/events/filter', '/api/events/archive'].includes(url.pathname)) {
      const archive = url.pathname.endsWith('/archive')
      if (archive && !signedIn) return json({ error: 'Sign in required.' }, 401)
      const range = archive ? 'archive' : url.pathname.endsWith('/filter') ? (url.searchParams.get('range') || '2w') : 'all'
      if (!archive && !Object.hasOwn(RANGES, range)) return json({ error: 'Invalid range.' }, 400)
      const clubId = url.searchParams.get('club_id')
      if (clubId && (!/^[0-9]{1,10}$/.test(clubId) || Number(clubId) < 1 || Number(clubId) > 2147483647)) {
        return json({ error: 'club_id must be a valid positive integer' }, 400)
      }
      let result = archive
        ? events.filter((event) => event.date >= addDays(clock.date, -120))
        : upcoming.filter((event) => RANGES[range] === null || event.date <= addDays(clock.date, RANGES[range]))
      if (clubId) result = result.filter((event) => Number(event.club_id) === Number(clubId))
      result = result.slice().sort((a, b) => a.start_datetime.localeCompare(b.start_datetime))
      const visible = signedIn ? result : result.filter((event) => event.date <= addDays(clock.date, 7))
      const locked = result.length - visible.length
      return json({ range, count: visible.length, events: visible.map(calendarEvent), limited: locked > 0, locked_count: locked })
    }
    if (url.pathname === '/api/saved-events' || url.pathname.startsWith('/api/saved-events/')) {
      if (!signedIn) return json({ error: 'Sign in required.' }, 401)
      const saved = JSON.parse(storage.getItem(SAVED_KEY) || '{}')
      if (method === 'GET' && url.pathname === '/api/saved-events') {
        const rows = events.filter((event) => !event._archived && saved[event.id])
          .sort((a, b) => a.start_datetime.localeCompare(b.start_datetime))
          .map((event) => ({ event_id: event.id, saved_at: saved[event.id], event: null, calendar: calendarEvent(event) }))
        return json({ count: rows.length, saved_events: rows })
      }
      if (method === 'POST' && url.pathname === '/api/saved-events') {
        let body
        try {
          body = JSON.parse(options.body)
        } catch (error) {
          if (!(error instanceof SyntaxError)) throw error
          return json({ error: 'Send the id of the event to save.' }, 400)
        }
        if (!Number.isInteger(body?.event_id) || body.event_id < 1) return json({ error: 'Send the id of the event to save.' }, 400)
        const event = events.find((item) => !item._archived && item.id === body.event_id)
        if (!event) return json({ error: "That event doesn't exist or has already happened." }, 404)
        const created = !saved[event.id]
        if (created) saved[event.id] = now().toISOString()
        storage.setItem(SAVED_KEY, JSON.stringify(saved))
        return json({ saved: { event_id: event.id, saved_at: saved[event.id], event: null, calendar: calendarEvent(event) }, created }, created ? 201 : 200)
      }
      const match = url.pathname.match(/^\/api\/saved-events\/([1-9][0-9]*)$/)
      if (method === 'DELETE' && match) {
        delete saved[match[1]]
        storage.setItem(SAVED_KEY, JSON.stringify(saved))
        return new Response(null, { status: 204 })
      }
    }
    return json({ error: `No preview route for ${method} ${url.pathname}` }, 404)
  }
}

export function mockRequest(path, options) {
  return createMockRequest({ storage: window.localStorage })(path, options)
}
