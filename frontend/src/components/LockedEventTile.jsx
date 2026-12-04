import { formatShortDate, formatTime } from '../dates'

// A locked event for logged out visitors. The server only sends date, time and free food,
// so the blurred lines are placeholders: there is nothing real underneath to un-blur.
const FAKE = [
  ['Student Club Association', 'General Meeting & Social', 'Hunter West, Room 714'],
  ['Hunter Society', 'Workshop and Networking Night', 'Thomas Hunter Hall'],
  ['Campus Collective', 'Movie Night with Snacks', 'Hunter North, Lobby'],
]

export default function LockedEventTile({ event, index = 0, onSignIn, showDate = false }) {
  const [club, title, place] = FAKE[index % FAKE.length]
  const when = `${showDate ? `${formatShortDate(event.date)} · ` : ''}${formatTime(event.start_time)}`
  return (
    <button
      type="button"
      className="tile tile-locked"
      onClick={onSignIn}
    >
      <span className="tile-blur" aria-hidden="true">
        <span className="tile-head">
          <span className="avatar fallback">HC</span>
          <span className="tile-club">
            <span className="tile-club-name">{club}</span>
            <span className="tile-when">{when}</span>
          </span>
          {event.free_food && <span className="food-pill">Free food</span>}
        </span>
        <strong className="tile-title">{title}</strong>
        <span className="tile-where">{place}</span>
      </span>
      <span className="tile-lock">
        <span className="tile-lock-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16">
            <rect x="5" y="11" width="14" height="10" rx="2" />
            <path d="M8 11V7a4 4 0 0 1 8 0v4" />
          </svg>
        </span>
        <span className="tile-lock-text">
          <strong>{event.free_food ? 'Free food event' : 'Locked event'} · {when}</strong>
          <span>Sign up free to see all events</span>
        </span>
      </span>
    </button>
  )
}
