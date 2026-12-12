import EventTile from './EventTile'
import LockedEventTile from './LockedEventTile'

export default function FoodView({ events, weekCount, live, now, onOpen, lockedFood = [], onSignIn, savedIds, onToggleSave }) {
  const count = live ? weekCount : events.length
  const where = live ? 'coming up this week' : 'in this view'
  return (
    <section aria-label="Free food events">
      <p className="food-banner">
        {count > 0 ? <><strong>{count}</strong> free food {count === 1 ? 'event' : 'events'} {where}</> : `No free food events ${where}`}
      </p>
      {events.map((event) => <EventTile key={event.event_id} event={event} now={now} onOpen={onOpen} saved={savedIds?.has(event.event_id)} onToggleSave={onToggleSave} />)}
      {lockedFood.length > 0 && onSignIn && (
        <>
          {lockedFood.slice(0, 4).map((event, index) => (
            <LockedEventTile key={`${event.date}-${index}`} event={event} index={index} onSignIn={onSignIn} showDate />
          ))}
          <div className="locked-teaser">
            <p>
              <span aria-hidden="true">🍕🔒 </span>
              <strong>{lockedFood.length} more free food {lockedFood.length === 1 ? 'event is' : 'events are'} locked.</strong>{' '}
              Signing up is free and takes one tap.
            </p>
            <button type="button" onClick={onSignIn}>Sign up free to see everything</button>
          </div>
        </>
      )}
    </section>
  )
}
