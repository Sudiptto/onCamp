import { safeHttpUrl } from './links.js'

// The backend marks events a club may have cancelled or changed (see backend/app/services/event_changes.py).
// `tone` is the style name, `fallback` is shown if the note is missing.
const KINDS = {
  cancelled: { label: 'Cancelled', tone: 'cancelled', fallback: 'The club posted that this event is cancelled.' },
  needs_confirmation: {
    label: 'Check details',
    tone: 'check',
    fallback: 'The club may have changed or cancelled this. Check their post.',
  },
  changed: { label: 'Updated', tone: 'changed', fallback: 'The club posted a change. Check their post to be sure.' },
}

export const isCancelled = (event) => event?.status === 'cancelled'

// The note ends with the link to the post that caused it, so that gets split off and shown as a real link.
// Any status we don't know about shows nothing, same as an event from before statuses existed.
export function eventNotice(event) {
  const kind = Object.hasOwn(KINDS, event?.status) ? KINDS[event.status] : null
  if (!kind) return null
  const note = typeof event.status_note === 'string' ? event.status_note : ''
  const link = /\s*(https?:\/\/\S+)\s*$/.exec(note)
  const text = (link ? note.slice(0, link.index) : note).trim() || kind.fallback
  return {
    status: event.status,
    tone: kind.tone,
    label: kind.label,
    text,
    url: safeHttpUrl(link?.[1]) ?? safeHttpUrl(event.post_link),
  }
}
