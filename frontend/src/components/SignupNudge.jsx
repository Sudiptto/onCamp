import { useCallback, useEffect, useRef, useState } from 'react'

import { NUDGES, WELCOME_DELAY_MS, canShow, markSeen } from '../signupNudges'

// Small card in the corner, not a modal: it never blocks the page or steals focus.
export function useSignupNudge(user, authLoading) {
  const [active, setActive] = useState(null)
  const shown = useRef(false)

  const trigger = useCallback((id) => {
    if (user || authLoading || !canShow(id, shown.current)) return
    shown.current = true
    markSeen(id)
    setActive(id)
  }, [user, authLoading])

  useEffect(() => {
    if (user || authLoading) return undefined
    const timer = window.setTimeout(() => trigger('welcome'), WELCOME_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [user, authLoading, trigger])

  // Signing in from anywhere clears it.
  useEffect(() => {
    if (user) setActive(null)
  }, [user])

  return { active, trigger, dismiss: () => setActive(null) }
}

export default function SignupNudge({ id, onSignIn, onDismiss }) {
  const nudge = NUDGES[id]

  useEffect(() => {
    function closeOnEscape(event) {
      if (event.key === 'Escape') onDismiss()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [onDismiss])

  if (!nudge) return null
  return (
    <aside className="signup-nudge" aria-labelledby="signup-nudge-title" aria-live="polite">
      <p className="eyebrow">{nudge.eyebrow}</p>
      <h2 id="signup-nudge-title">{nudge.title}</h2>
      <p>{nudge.body}</p>
      <div className="signup-nudge-actions">
        <button type="button" className="signup-nudge-cta" onClick={() => { onDismiss(); onSignIn() }}>
          {nudge.cta}
        </button>
        <button type="button" className="signup-nudge-later" onClick={onDismiss}>Not now</button>
      </div>
    </aside>
  )
}
