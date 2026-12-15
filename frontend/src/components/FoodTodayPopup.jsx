import { useEffect } from 'react'

// Small corner card like SignupNudge: not a modal, never blocks the page or steals focus.
export default function FoodTodayPopup({ copy, onSignIn, onDismiss }) {
  useEffect(() => {
    function closeOnEscape(event) {
      if (event.key === 'Escape') onDismiss()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [onDismiss])

  return (
    <aside className="signup-nudge food-today" aria-labelledby="food-today-title" aria-live="polite">
      <p className="eyebrow">Free food 🍕</p>
      <h2 id="food-today-title">{copy.title}</h2>
      <p>{copy.body}</p>
      <div className="signup-nudge-actions">
        <button type="button" className="signup-nudge-cta" onClick={onSignIn}>{copy.cta}</button>
        <button type="button" className="signup-nudge-later" onClick={onDismiss}>Not now</button>
      </div>
    </aside>
  )
}
