import { useEffect } from 'react'

import { PILL_MS } from '../recentSignIns'

// A small pill at the top that fades itself out. Never blocks the page or takes focus.
export default function RecentSignInsPill({ text, onDone }) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, PILL_MS)
    return () => window.clearTimeout(timer)
  }, [onDone])

  return <p className="recent-pill" role="status">{text}</p>
}
