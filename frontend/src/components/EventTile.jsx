import { eventNotice } from '../eventStatus.js'
import { hostLabel, whenLabel } from '../filters.js'
import ClubMark from './ClubMark'

export default function EventTile({ event, now, onOpen }) {
  const when = whenLabel(event, now)
  const notice = eventNotice(event)
  const cancelled = notice?.status === 'cancelled'
  const soon = !cancelled && (when.startsWith('Starting') || when === 'Happening now')
  return (
    <button type="button" className={cancelled ? 'tile is-cancelled' : 'tile'} onClick={() => onOpen(event)}>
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
}
