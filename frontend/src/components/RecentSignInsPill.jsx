import { useEffect, useRef } from 'react'

import { PILL_MS } from '../recentSignIns'

export default function RecentSignInsPill({ text, onDone }) {
  // ref, so a new onDone on each render does not restart the timer
  const done = useRef(onDone)
  done.current = onDone

  useEffect(() => {
    const timer = window.setTimeout(() => done.current(), PILL_MS)
    return () => window.clearTimeout(timer)
  }, [])

  return <p className="recent-pill" role="status">{text}</p>
}
