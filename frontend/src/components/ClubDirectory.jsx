import { useEffect, useRef, useState } from 'react'

import { fetchClubDirectory } from '../api'
import ClubMark from './ClubMark'
import { safeHttpUrl } from '../links.js'

export default function ClubDirectory({ onBack }) {
  const heading = useRef(null)
  const [clubs, setClubs] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    heading.current?.focus()
  }, [])

  useEffect(() => {
    let cancelled = false
    setError('')
    fetchClubDirectory()
      .then((data) => {
        if (!cancelled) setClubs(data.clubs)
      })
      .catch((err) => {
        if (!cancelled) setError(err.message)
      })
    return () => { cancelled = true }
  }, [attempt])

  return (
    <section aria-labelledby="directory-heading">
      <button type="button" className="directory-back" onClick={onBack}>Back to previous section</button>
      <div className="club-intro">
        <h2 id="directory-heading" ref={heading} tabIndex={-1}>Clubs found for Hunter College</h2>
        <p>Explore clubs on Instagram. Links open in a new tab.</p>
      </div>
      {!clubs && !error && <p className="status-line" role="status">Loading clubs...</p>}
      {error && (
        <div role="alert" className="directory-error">
          <p>Could not load clubs: {error}</p>
          <button type="button" className="directory-back" onClick={() => setAttempt((value) => value + 1)}>Try again</button>
        </div>
      )}
      {clubs?.length === 0 && <p className="empty">No clubs found yet.</p>}
      {clubs?.length > 0 && (
        <ul className="club-list">
          {clubs.map((club) => (
            <li key={club.id}>
              <a className="club-row directory-link" href={safeHttpUrl(club.link)} target="_blank" rel="noopener noreferrer">
                <ClubMark name={club.name} src={club.image} />
                <span className="club-row-text">
                  <strong>{club.name}</strong>
                  <span className="club-handle">@{club.handle}</span>
                  <span className="directory-link-label">Visit Instagram (opens in a new tab)</span>
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
