// Gentle sign-up prompts for logged out visitors. To add one: add an entry here and call
// trigger('<id>') where it should appear. Each nudge shows at most once per browser, and at
// most one per visit, so nobody gets nagged.

export const NUDGES = {
  welcome: {
    eyebrow: 'New at Hunter',
    title: "Hey! We're a brand-new app 👋",
    body: "onCamp is built by Hunter students. We'd love it if you signed up — it's free and helps show clubs people care.",
    cta: 'Sign up free',
  },
  food: {
    eyebrow: 'Free food',
    title: 'More free food is hiding 🍕',
    body: 'Signed-in students see every event with free food, all week. It takes one tap with Google.',
    cta: 'Show me the food',
  },
}

export const WELCOME_DELAY_MS = 20000
const SEEN_KEY = 'oncamp.nudges.seen'

// Browser storage can be missing or blocked (private modes). Then nudges just show once per visit.
function readSeen() {
  try {
    return new Set(JSON.parse(window.localStorage.getItem(SEEN_KEY) || '[]'))
  } catch {
    return new Set()
  }
}

export function markSeen(id) {
  try {
    const seen = readSeen()
    seen.add(id)
    window.localStorage.setItem(SEEN_KEY, JSON.stringify([...seen]))
  } catch {
    // ignore: storage unavailable
  }
}

export function canShow(id, shownThisVisit) {
  return Boolean(NUDGES[id]) && !shownThisVisit && !readSeen().has(id)
}
