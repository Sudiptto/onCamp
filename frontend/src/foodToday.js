import { daysUntil, toISODate } from './dates.js'
import { formatClock, hasClockTime } from './filters.js'

// Two free-food pop-ups for signed-out visitors, each at most once a day: the hook when the app opens on
// Home, and the weekly count when they open the Food tab. Signing in lets them save events and add them
// to their calendar. Times and counts come from the real events.

const SEEN_KEY = 'oncamp.foodToday.seen'
const FALLBACK_LENGTH_MIN = 180 // no end time on the post: assume it runs about 3 hours

function toMinutes(time) {
  if (!time) return null
  const [hour, minute] = time.split(':').map(Number)
  return Number.isNaN(hour) ? null : hour * 60 + (minute || 0)
}

// Works on visible events and on the anonymous "locked" placeholders (date, start_time, free_food only).
export function foodToday(events = [], lockedEvents = [], now = new Date()) {
  const today = toISODate(now)
  const current = now.getHours() * 60 + now.getMinutes()
  const rows = []

  const add = (event, locked) => {
    if (!event.free_food || event.date !== today || !hasClockTime(event)) return
    const start = toMinutes(event.start_time)
    const end = toMinutes(event.end_time)
    const hasEnd = end !== null && end > start
    if (current >= (hasEnd ? end : start + FALLBACK_LENGTH_MIN)) return
    rows.push({
      key: locked ? `locked-${rows.length}-${event.start_time}` : event.event_id,
      start,
      time: hasEnd
        ? `${formatClock(event.start_time)} – ${formatClock(event.end_time)}`
        : formatClock(event.start_time),
      live: current >= start,
      locked,
      name: locked ? '' : event.event_name,
      location: locked ? '' : event.location || '',
    })
  }

  events.forEach((event) => add(event, false))
  lockedEvents.forEach((event) => add(event, true))
  rows.sort((a, b) => a.start - b.start)
  return rows
}

const clock = (minutes) => formatClock(`${Math.floor(minutes / 60) % 24}:${minutes % 60}`)
const FIND_OUT_LAG_MIN = 120 // word usually gets around a couple of hours after the food is out
const WEEK_MIN_FOOD = 3 // "more than 2" free food events in the week

const longDate = (date) => date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })

// Free food in the next 7 days (today through six days out, same as the This Week filter), counting the
// anonymous locked placeholders too. Not-yet-over events only for today.
export function foodThisWeek(events = [], lockedEvents = [], now = new Date()) {
  const today = toISODate(now)
  const inWeek = (event) => {
    const days = daysUntil(event.date, today)
    return Boolean(event.free_food) && days >= 0 && days <= 6
  }
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 6)
  return {
    count: events.filter(inWeek).length + lockedEvents.filter(inWeek).length,
    range: `${longDate(now)} – ${longDate(end)}`,
  }
}

// Home: the hook, free food at 5 PM but you find out at 7 PM. Uses today's next free food that isn't over
// yet (already started counts), else a lunchtime example.
export function hookCopy(rows = []) {
  const next = rows[0]
  const [food, late] = next ? [next.start, next.start + FIND_OUT_LAG_MIN] : [14 * 60, 14 * 60 + FIND_OUT_LAG_MIN]
  return {
    title: `Free food at ${clock(food)}, but you find out at ${clock(late)}`,
    body: "Sign in to save events and add them to your calendar, so you hear about it before it's gone.",
    cta: 'Sign in to save events',
  }
}

// Food tab: more than 2 free food events coming this week, so lead with the count and the dates.
export const weekQualifies = (week) => week.count >= WEEK_MIN_FOOD

export function weekCopy(week) {
  return {
    title: `${week.count} free food events this week (${week.range})`,
    body: 'Sign in to check it out now!',
    cta: 'Sign in to check it out',
  }
}

// Once per day per browser, tracked separately for each pop-up ('hook' or 'week'). If storage is blocked
// it just shows once per visit.
const seenKey = (kind) => (kind === 'hook' ? SEEN_KEY : `${SEEN_KEY}.${kind}`)

export function shownToday(today, kind = 'hook') {
  try {
    return window.localStorage.getItem(seenKey(kind)) === today
  } catch {
    return false
  }
}

export function markShownToday(today, kind = 'hook') {
  try {
    window.localStorage.setItem(seenKey(kind), today)
  } catch {
    // ignore: storage unavailable
  }
}
