import { formatLongDate } from '../dates'
import { downloadIcsEvents } from '../calendar'
import { eventNotice } from '../eventStatus.js'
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
        {events.length > 0 && !loading && !error && (
          <div className="saved-panel-actions">
            <button type="button" className="saved-panel-action" onClick={() => downloadIcsEvents(events)}>
              Export saved events (.ics)
            </button>
            <button type="button" className="saved-panel-all" onClick={onViewAll}>
              View all saved
            </button>
          </div>
        )}
      </div>
      {events.length > 0 && !loading && !error && (
        <p className="saved-export-help">Download, then import into Google Calendar.</p>
      )}
      {!loading && !error && events.length === 0 && (
        <p className="saved-panel-empty">Save an event to find it here later.</p>
      )}
      {preview.length > 0 && (
        <ul className="saved-panel-list">
          {preview.map((event) => {
            const notice = eventNotice(event)
            return (
              <li key={event.event_id}>
                <button type="button" className="saved-panel-event" onClick={() => onOpen(event)}>
                  <strong>{event.event_name}</strong>
                  <span>
                    {formatLongDate(event.date)} · {hostLabel(event)}
                    {notice && <> · <b className={`status-text is-${notice.tone}`}>{notice.label}</b></>}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
