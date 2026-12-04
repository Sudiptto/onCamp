import { forwardRef, useEffect, useRef } from 'react'

import { formatLongDate, formatShortDate } from '../dates'
import EventTile from './EventTile'

const DateEventsSidebar = forwardRef(function DateEventsSidebar({
  date,
  events,
  now,
  loading,
  error,
  emptyLabel = 'No events on this date.',
  neighbors,
  lockedCount = 0,
  onOpen,
  onJump,
  onSignIn,
  onBackToCalendar,
}, ref) {
  const listRef = useRef(null)

  // A new day starts at its first event, not wherever the previous day's list was scrolled to by the user.
  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = 0
  }, [date])

  const hasJumps = Boolean(neighbors?.prev || neighbors?.next)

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
          <p>{emptyLabel}</p>
          {lockedCount > 0 && onSignIn && (
            <p className="sidebar-locked">
              {lockedCount} later event{lockedCount === 1 ? ' is' : 's are'} hidden.{' '}
              <button type="button" className="sidebar-link" onClick={onSignIn}>Sign in to see them</button>
            </p>
          )}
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
            <EventTile key={event.event_id} event={event} now={now} onOpen={onOpen} />
          ))}
        </div>
      )}
    </aside>
  )
})

export default DateEventsSidebar
