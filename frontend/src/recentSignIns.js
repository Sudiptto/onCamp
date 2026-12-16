// "People signed in recently" for signed-out visitors. Pill once per visit, banner once a day.

const PILL_KEY = 'oncamp.recentPill.seen'
const BANNER_KEY = 'oncamp.recentBanner.seen'
export const PILL_MS = 8000 // matches pill-life in index.css
export const BANNER_MS = 3500 // matches recent-banner-life in index.css

export function recentSignInsText(count, formatCount) {
  return `${formatCount(count)} people signed in recently`
}

export function recentShownThisVisit() {
  try {
    return window.sessionStorage.getItem(PILL_KEY) === '1'
  } catch {
    return false
  }
}

export function markRecentShown() {
  try {
    window.sessionStorage.setItem(PILL_KEY, '1')
  } catch {
    // ignore: storage unavailable
  }
}

export function recentBannerShownToday(today) {
  try {
    return window.localStorage.getItem(BANNER_KEY) === today
  } catch {
    return false
  }
}

export function markRecentBannerShown(today) {
  try {
    window.localStorage.setItem(BANNER_KEY, today)
  } catch {
    // ignore: storage unavailable
  }
}
