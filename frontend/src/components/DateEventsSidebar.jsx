import { forwardRef, useEffect, useRef } from 'react'

import { formatLongDate, formatShortDate } from '../dates'
import EventTile from './EventTile'
import LockedEventTile from './LockedEventTile'

const DateEventsSidebar = forwardRef(function DateEventsSidebar({
  date,
  events,
  now,
  loading,
  error,
  emptyLabel = 'No events on this date.',
  neighbors,
  lockedCount = 0,
  lockedEvents = [],
  onOpen,
  onJump,
  savedIds,
  onToggleSave,
  onSignIn,
  onBackToCalendar,
}, ref) {
  const listRef = useRef(null)

  // A new day starts at its first event, not wherever the previous day's list was scrolled to by the user.
  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = 0
  }, [date])

  const hasJumps = Boolean(neighbors?.prev || neighbors?.next)
  const lockedNote = lockedEvents.length > 0 && onSignIn ? (
    <div className="sidebar-locked-list">
      {lockedEvents.slice(0, 3).map((event, index) => (
        <LockedEventTile key={`${event.date}-${index}`} event={event} index={index} onSignIn={onSignIn} />
      ))}
      {lockedEvents.length > 3 && (
        <button type="button" className="locked-more" onClick={onSignIn}>
          <span aria-hidden="true">🔒 </span>{lockedEvents.length - 3} more locked on this day · Sign up free
        </button>
      )}
    </div>
  ) : lockedCount > 0 && onSignIn && (
    <p className="sidebar-locked">
      <span aria-hidden="true">🔒 </span>
      {events.length > 0 ? `${lockedCount} more` : lockedCount} event{lockedCount === 1 ? ' is' : 's are'} locked on this day.{' '}
      <button type="button" className="sidebar-link" onClick={onSignIn}>Sign up free to see {lockedCount === 1 ? 'it' : 'them'}</button>
    </p>
  )

  return (
    <aside ref={ref} tabIndex={-1} className="date-events-sidebar" aria-label={`Events for ${formatLongDate(date)}`}>
      {onBackToCalendar && (
        <button type="button" className="sidebar-back" onClick={onBackToCalendar}>
          <span aria-hidden="true">↑</span> Back to calendar
        </button>
      )}
      <div className="sidebar-header" aria-live="polite">
        <h2>Events on {formatLongDate(date)}</h2>
        {!loading && !error && events.length > 0 && (
          <span className="event-count" aria-label={`${events.length} event${events.length === 1 ? '' : 's'}`}>
            {events.length}
          </span>
        )}
      </div>
      {loading ? (
        <p className="sidebar-empty">Loading events...</p>
      ) : error ? (
        <p className="sidebar-empty" role="alert">{error}</p>
      ) : events.length === 0 ? (
        <div className="sidebar-empty">
          {lockedNote || <p>{emptyLabel}</p>}
          {hasJumps && onJump && (
            <div className="sidebar-jumps">
              {neighbors.prev && (
                <button type="button" onClick={() => onJump(neighbors.prev)}>
                  <span aria-hidden="true">←</span> {formatShortDate(neighbors.prev)}
                </button>
              )}
              {neighbors.next && (
                <button type="button" onClick={() => onJump(neighbors.next)}>
                  {formatShortDate(neighbors.next)} <span aria-hidden="true">→</span>
                </button>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="sidebar-events" ref={listRef}>
          {events.map((event) => (
            <EventTile key={event.event_id} event={event} now={now} onOpen={onOpen} saved={savedIds?.has(event.event_id)} onToggleSave={onToggleSave} />
          ))}
          {lockedNote}
        </div>
      )}
    </aside>
  )
})

export default DateEventsSidebar
