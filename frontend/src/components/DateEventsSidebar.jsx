import { formatLongDate } from '../dates'
import EventTile from './EventTile'

export default function DateEventsSidebar({ date, events, now, loading, error, onOpen }) {
  return (
    <aside className="date-events-sidebar" aria-label={`Events for ${formatLongDate(date)}`}>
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
        <div className="sidebar-empty"><p>No events on this date.</p></div>
      ) : (
        <div className="sidebar-events">
          {events.map((event) => (
            <EventTile key={event.event_id} event={event} now={now} onOpen={onOpen} />
          ))}
        </div>
      )}
    </aside>
  )
}
