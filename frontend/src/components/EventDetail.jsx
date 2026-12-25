import { useEffect } from 'react'

import { downloadIcs, googleCalendarUrl } from '../calendar'
import { formatLongDate, formatTimeRange } from '../dates'
import { eventNotice } from '../eventStatus.js'
import { hasClockTime, hostsOf, instagramHandle } from '../filters.js'
import useDialogFocus from '../useDialogFocus'
import ClubMark from './ClubMark'
import EventTile from './EventTile'
import { safeHttpUrl } from '../links.js'

// bottom sheet on phones, centered card on desktop. Escape or tapping outside closes it
export default function EventDetail({ event, now, saved, related, onClose, onToggleSave, onCalendarAction, onRegisterAction, onOpen }) {
  const dialogRef = useDialogFocus()

  useEffect(() => {
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previousOverflow
    }
  }, [])

  useEffect(() => {
    const onKey = (key) => key.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const hosts = hostsOf(event)
  const posts = event.posts?.length > 1 ? event.posts : []
  const notice = eventNotice(event)
  const cancelled = notice?.status === 'cancelled'

  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <section ref={dialogRef} tabIndex={-1} className="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title" onClick={(click) => click.stopPropagation()}>
        <button type="button" className="sheet-close" aria-label="Close" onClick={onClose}>×</button>

        <ul className={hosts.length > 1 ? 'sheet-hosts is-shared' : 'sheet-hosts'} aria-label={hosts.length > 1 ? 'Hosting clubs' : 'Hosting club'}>
          {hosts.map((host) => {
            const handle = instagramHandle(host.club_link)
            return (
              <li key={host.club_id} className="sheet-club">
                <ClubMark name={host.club_name} src={host.club_pfp} />
                <span>
                  <a href={safeHttpUrl(host.club_link)} target="_blank" rel="noreferrer">{host.club_name}</a>
                  {handle && <span className="sheet-handle">@{handle}</span>}
                </span>
              </li>
            )
          })}
        </ul>

        <h2 id="sheet-title">{event.event_name}</h2>
        {event.free_food && <p className="food-pill is-large">Free food</p>}
        {notice && (
          <p className={`event-notice is-${notice.tone}`} role="note">
            <strong>{notice.label}.</strong> {notice.text}
            {notice.url && <> <a href={notice.url} target="_blank" rel="noreferrer">See the club's post ↗</a></>}
          </p>
        )}

        <dl className="sheet-facts">
          <div>
            <dt>When</dt>
            <dd>{formatLongDate(event.date)}<span>{hasClockTime(event) ? formatTimeRange(event.start_time, event.end_time) : 'Time not specified'}</span></dd>
          </div>
          <div>
            <dt>Where</dt>
            <dd>{event.location || 'Location not specified'}<span>Hunter College</span></dd>
          </div>
        </dl>
        {!cancelled && (
          <p className="verify-note">
            Plans can change last minute. Verify with {hosts.length > 1 ? 'the clubs\' Instagram pages' : 'the club\'s Instagram page'} before you go.
          </p>
        )}

        {posts.length === 0 && safeHttpUrl(event.post_link) && (
          <p className="post-source">
            <a href={safeHttpUrl(event.post_link)} target="_blank" rel="noreferrer">View original post ↗</a>
          </p>
        )}
        {/* list every post on a combined card so none get hidden */}
        {posts.length > 0 && (
          <ul className="post-source" aria-label="Posts about this event">
            {posts.map((post, index) => (
              <li key={post.post_link || index}>
                <strong>{post.event_name}</strong> · {post.club_name}
                {safeHttpUrl(post.post_link) && <> · <a href={safeHttpUrl(post.post_link)} target="_blank" rel="noreferrer">Post ↗</a></>}
                {safeHttpUrl(post.event_link) && <> · <a href={safeHttpUrl(post.event_link)} target="_blank" rel="noreferrer" onClick={onRegisterAction}>Register ↗</a></>}
              </li>
            ))}
          </ul>
        )}

        {/* a cancelled event has nothing to add or sign up for, but a saved one can still be removed */}
        {(!cancelled || (saved && event.id != null)) && (
          <div className="sheet-actions">
            {!cancelled && <a className="btn btn-primary" href={googleCalendarUrl(event)} target="_blank" rel="noreferrer" onClick={onCalendarAction}>Add to Google Calendar</a>}
            {!cancelled && <button type="button" className="btn" onClick={(click) => onCalendarAction(click) && downloadIcs(event)}>Download .ics</button>}
            {event.id != null && (
              <button type="button" className={saved ? 'btn is-saved' : 'btn'} aria-pressed={saved} onClick={() => onToggleSave(event)}>
                {saved ? 'Saved' : 'Save'}
              </button>
            )}
            {!cancelled && safeHttpUrl(event.event_link) && <a className="btn" href={safeHttpUrl(event.event_link)} target="_blank" rel="noreferrer" onClick={onRegisterAction}>Register</a>}
          </div>
        )}

        <h3>{hosts.length > 1 ? 'More from these clubs' : 'More from this club'}</h3>
        {related.length > 0
          ? related.map((other) => <EventTile key={other.event_id} event={other} now={now} onOpen={onOpen} />)
          : <p className="empty">No other upcoming events from {hosts.length > 1 ? 'these clubs' : 'this club'} right now.</p>}
      </section>
    </div>
  )
}
