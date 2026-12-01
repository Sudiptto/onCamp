export class ApiError extends Error {
  constructor(message, status, code) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function apiUrl(path, origin = import.meta.env?.VITE_API_ORIGIN || '') {
  return `${origin.replace(/\/+$/, '')}${path}`
}

export const useMockApi = typeof import.meta.env !== 'undefined' && import.meta.env.DEV && import.meta.env.MODE !== 'api'

async function request(path, options) {
  if (useMockApi) {
    const { mockRequest } = await import('./mockRoutes.js')
    return mockRequest(path, options)
  }
  return fetch(apiUrl(path), options)
}

async function readJson(response) {
  const body = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new ApiError(body.error || `API returned ${response.status}`, response.status, body.code)
  }
  return body
}

async function getJson(path) {
  try {
    return await readJson(await request(path, { credentials: 'include' }))
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error('Could not reach the API. Check your connection and backend configuration.')
    }
    throw error
  }
}

export function fetchEvents({ mode, range, clubId, includeRecent = false }) {
  const params = new URLSearchParams()
  if (clubId) params.set('club_id', clubId)

  if (mode === 'archive') {
    const query = params.toString()
    return getJson(`/api/events/archive${query ? `?${query}` : ''}`)
  }

  if (range === 'all' && !clubId && !includeRecent) {
    return getJson('/api/events')
  }

  params.set('range', range)
  if (includeRecent) params.set('include_recent', '1')
  return getJson(`/api/events/filter?${params.toString()}`)
}

export async function fetchClubOptions({ includeArchive = false, includeRecent = false } = {}) {
  const [upcoming, archive] = await Promise.all([
    fetchEvents({ mode: 'upcoming', range: 'all', includeRecent }),
    includeArchive ? getJson('/api/events/archive') : Promise.resolve({ events: [] }),
  ])
  const clubs = new Map()
  for (const event of [...upcoming.events, ...archive.events]) {
    clubs.set(event.club_id, event.club_name)
  }
  return [...clubs.entries()]
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name))
}


// Auth requests send the session cookie plus a CSRF header.
let csrfToken = ''

async function authRequest(path, options = {}) {
  let response
  try {
    response = await request(path, {
      ...options,
      credentials: 'include',
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(options.headers || {}),
      },
    })
  } catch {
    throw new ApiError('Could not reach onCamp. Check your connection and try again.', 0)
  }
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new ApiError(body.error || `Request failed (${response.status})`, response.status, body.code)
  if (body.csrf_token) csrfToken = body.csrf_token
  return body
}

async function ensureCsrfToken() {
  if (csrfToken) return csrfToken
  const body = await authRequest('/api/auth/csrf')
  csrfToken = body.csrf_token
  return csrfToken
}

async function sendChangingRequest(path, options) {
  const send = async () =>
    authRequest(path, {
      ...options,
      headers: {
        'X-CSRF-Token': await ensureCsrfToken(),
        ...(options.headers || {}),
      },
    })
  try {
    return await send()
  } catch (error) {
    // 403 usually means the CSRF token went stale, so grab a new one and try once more
    if (error.status === 403) {
      csrfToken = ''
      return send()
    }
    throw error
  }
}

async function postAuth(path, values = {}) {
  return sendChangingRequest(path, {
    method: 'POST',
    body: JSON.stringify(values),
  })
}

export function listSavedEvents() {
  return authRequest('/api/saved-events')
}

export function saveEvent(eventId) {
  return sendChangingRequest('/api/saved-events', {
    method: 'POST',
    body: JSON.stringify({ event_id: eventId }),
  })
}

export function unsaveEvent(eventId) {
  return sendChangingRequest(`/api/saved-events/${eventId}`, { method: 'DELETE' })
}

export async function getCurrentUser() {
  await ensureCsrfToken()
  const result = await authRequest('/api/auth/me')
  return result.user
}

// credential is the token the Google button gives us. The server checks it.
export function loginWithGoogle(credential) {
  return postAuth('/api/auth/google', { credential })
}

export function logoutAccount() {
  return postAuth('/api/auth/logout')
}

export const fetchStats = () => getJson('/api/stats')

let clubsRequest

export function fetchClubDirectory() {
  if (!clubsRequest) {
    clubsRequest = getJson('/api/clubs').catch((error) => {
      clubsRequest = undefined
      throw error
    })
  }
  return clubsRequest
}
