import { formatLongDate, formatTimeRange, toISODate } from '../dates'
import { eventNotice } from '../eventStatus.js'
import { groupByDate, hasClockTime, hostLabel, pickFeatured, whenLabel } from '../filters.js'
import ClubMark from './ClubMark'
import EventTile from './EventTile'
import LockedEventTile from './LockedEventTile'

const LOCKED_PER_DAY = 3

// `live` is the normal upcoming view. Archive and Saved skip the "happening today" card.
export default function HomeView({ events, now, live, title, onOpen, lockedEvents = [], onSignIn, savedIds, onToggleSave }) {
  const today = toISODate(now)
  const featured = live ? pickFeatured(events, now) : null
  const featuredNotice = featured ? eventNotice(featured) : null
  const todayCount = live ? events.filter((event) => event.date === today).length : 0
  const rest = featured ? events.filter((event) => event !== featured) : events

  const days = groupByDate(rest)
  // Days that only have locked events still get a heading, so visitors see how much they're missing.
  const lockedByDate = new Map()
  for (const event of lockedEvents) {
    lockedByDate.set(event.date, [...(lockedByDate.get(event.date) ?? []), event])
  }
  for (const date of lockedByDate.keys()) {
    if (!days.some((day) => day.date === date)) days.push({ date, events: [] })
  }
  days.sort((a, b) => a.date.localeCompare(b.date))

  return (
    <>
      {featured && (
        <section aria-labelledby="today-heading">
          <div className="section-head">
            <h2 id="today-heading">Happening today</h2>
            <span>{todayCount} {todayCount === 1 ? 'event' : 'events'}</span>
          </div>
          <button type="button" className="hero" onClick={() => onOpen(featured)}>
            <span className="hero-top">
              <ClubMark name={featured.club_name} src={featured.club_pfp} />
              <span className="hero-club">{hostLabel(featured)}</span>
              {featured.free_food && <span className="food-pill">Free food</span>}
              {featuredNotice && <span className={`status-pill is-${featuredNotice.tone}`}>{featuredNotice.label}</span>}
            </span>
            <span className="hero-title">{featured.event_name}</span>
            <span className="hero-when">{whenLabel(featured, now)}{hasClockTime(featured) && ` · ${formatTimeRange(featured.start_time, featured.end_time)}`}</span>
            <span className="hero-where">{featured.location || 'Location not specified'}</span>
          </button>
        </section>
      )}

      {days.length > 0 && (
        <section aria-labelledby="upcoming-heading">
          <div className="section-head"><h2 id="upcoming-heading">{title}</h2></div>
          {days.map((day) => (
            <div key={day.date} className="home-day">
              <h3>{formatLongDate(day.date)}</h3>
              {day.events.map((event) => <EventTile key={event.event_id} event={event} now={now} onOpen={onOpen} saved={savedIds?.has(event.event_id)} onToggleSave={onToggleSave} />)}
              <LockedDay events={lockedByDate.get(day.date) ?? []} onSignIn={onSignIn} />
            </div>
          ))}
        </section>
      )}
    </>
  )
}

function LockedDay({ events, onSignIn }) {
  if (!events.length || !onSignIn) return null
  const extra = events.length - LOCKED_PER_DAY
  return (
    <>
      {events.slice(0, LOCKED_PER_DAY).map((event, index) => (
        <LockedEventTile key={`${event.date}-${index}`} event={event} index={index} onSignIn={onSignIn} />
      ))}
      {extra > 0 && (
        <button type="button" className="locked-more" onClick={onSignIn}>
          <span aria-hidden="true">🔒 </span>{extra} more locked on this day · Sign up free
        </button>
      )}
    </>
  )
}
