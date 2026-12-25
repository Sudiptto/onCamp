import { eventNotice } from '../eventStatus.js'
import { hostLabel, whenLabel } from '../filters.js'
import ClubMark from './ClubMark'

// A bookmark shows when a save handler is passed and the event can be saved (archived ones can't).
// It sits next to the tile and not inside it, because a button can't hold another button.
export default function EventTile({ event, now, onOpen, saved = false, onToggleSave }) {
  const when = whenLabel(event, now)
  const notice = eventNotice(event)
  const cancelled = notice?.status === 'cancelled'
  const soon = !cancelled && (when.startsWith('Starting') || when === 'Happening now')
  // a cancelled event can't be newly saved, but one that was saved can still be removed
  const canSave = Boolean(onToggleSave) && event.id != null && (!cancelled || saved)
  const body = (
    <button
      type="button"
      className={['tile', cancelled && 'is-cancelled', canSave && 'has-save'].filter(Boolean).join(' ')}
      onClick={() => onOpen(event)}
    >
      <span className="tile-head">
        <ClubMark name={event.club_name} src={event.club_pfp} />
        <span className="tile-club">
          <span className={event.hosts?.length > 1 ? 'tile-club-name is-shared' : 'tile-club-name'}>{hostLabel(event)}</span>
          <span className={soon ? 'tile-when is-soon' : 'tile-when'}>{when}</span>
        </span>
        {event.free_food && <span className="food-pill">Free food</span>}
        {notice && <span className={`status-pill is-${notice.tone}`}>{notice.label}</span>}
      </span>
      <strong className="tile-title">{event.event_name}</strong>
      <span className="tile-where">{event.location || 'Location not specified'}</span>
    </button>
  )
  if (!canSave) return body
  return (
    <div className="tile-wrap">
      {body}
      <button
        type="button"
        className={saved ? 'tile-save is-saved' : 'tile-save'}
        aria-pressed={saved}
        aria-label={saved ? `Remove ${event.event_name} from saved` : `Save ${event.event_name}`}
        onClick={() => onToggleSave(event)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M6 3h12v18l-6-4-6 4z" /></svg>
      </button>
    </div>
  )
}
