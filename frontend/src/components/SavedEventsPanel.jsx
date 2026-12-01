import { formatLongDate } from '../dates'
import { hostLabel, sortEvents } from '../filters.js'

export default function SavedEventsPanel({ events, loading, error, onOpen, onViewAll }) {
  const preview = sortEvents(events).slice(0, 3)

  return (
    <section className="saved-panel" aria-labelledby="saved-heading">
      <div className="saved-panel-head">
        <div>
          <h2 id="saved-heading">Saved events</h2>
          <p>{loading ? 'Loading saved events…' : error ? 'Saved events unavailable' : `${events.length} saved`}</p>
        </div>
        {events.length > 0 && (
          <button type="button" className="saved-panel-all" onClick={onViewAll}>
            View all saved
          </button>
        )}
      </div>
      {!loading && !error && events.length === 0 && (
        <p className="saved-panel-empty">Save an event to find it here later.</p>
      )}
      {preview.length > 0 && (
        <ul className="saved-panel-list">
          {preview.map((event) => (
            <li key={event.event_id}>
              <button type="button" className="saved-panel-event" onClick={() => onOpen(event)}>
                <strong>{event.event_name}</strong>
                <span>{formatLongDate(event.date)} · {hostLabel(event)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
