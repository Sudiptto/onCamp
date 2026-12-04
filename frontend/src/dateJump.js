// Small pure helpers for the calendar day sidebar, kept free of any DOM access so node:test can cover them.

// Text for the floating pill that leads phone users at the day sidebar, for example "3 events · Fri, Dec 4".
export function pillText(count, shortDate) {
  if (count === 0) return `No events · ${shortDate}`
  return `${count} ${count === 1 ? 'event' : 'events'} · ${shortDate}`
}

// Closest dates with events before and after the selected day, used for the empty-day shortcuts. ISO dates
// (YYYY-MM-DD) sort correctly as plain strings, so there is no need to parse them into Date objects first.
export function neighborDates(dates, selected) {
  let prev = null
  let next = null
  for (const date of dates) {
    if (date < selected && (prev === null || date > prev)) prev = date
    if (date > selected && (next === null || date < next)) next = date
  }
  return { prev, next }
}

// Hidden-event count to mention on an empty day. Logged-out visitors only receive the next week of events,
// so a date after the last event they can see may still hold events that they cannot see until they sign in.
export function lockedForDate(payload, visibleEvents, selected) {
  if (!payload?.limited || !payload.locked_count) return 0
  // The server says how many are hidden on each day; fall back for older responses.
  if (payload.locked_dates) return payload.locked_dates[selected] ?? 0
  const last = visibleEvents.reduce((max, event) => (event.date > max ? event.date : max), '')
  return selected > last ? payload.locked_count : 0
}
