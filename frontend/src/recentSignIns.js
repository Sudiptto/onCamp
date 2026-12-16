// Light "80+ people signed in recently" pill. The big total ("100+ people signed in") lives in the header;
// this is the quieter, fresher number. Once per day per browser, signed-out visitors only.

const SEEN_KEY = 'oncamp.recentPill.seen'
export const PILL_MS = 6000

export function recentSignInsText(count, formatCount) {
  return `${formatCount(count)} people signed in recently`
}

export function recentShownToday(today) {
  try {
    return window.localStorage.getItem(SEEN_KEY) === today
  } catch {
    return false
  }
}

export function markRecentShown(today) {
  try {
    window.localStorage.setItem(SEEN_KEY, today)
  } catch {
    // ignore: storage unavailable
  }
}
