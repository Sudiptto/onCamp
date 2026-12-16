import { useEffect, useRef } from 'react'

import { BANNER_MS } from '../recentSignIns'

export default function RecentSignInsBanner({ text, onDone }) {
  const done = useRef(onDone)
  done.current = onDone

  useEffect(() => {
    const timer = window.setTimeout(() => done.current(), BANNER_MS)
    return () => window.clearTimeout(timer)
  }, [])

  return <p className="recent-banner" role="status">{text}</p>
}
