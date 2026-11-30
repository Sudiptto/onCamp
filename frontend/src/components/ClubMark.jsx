import { useState } from 'react'
import { safeHttpUrl } from '../links.js'

function initials(name) {
  return name
    .split(' ')
    .filter((part) => part && part[0] === part[0].toUpperCase())
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
}

export default function ClubMark({ name, src }) {
  const [failed, setFailed] = useState(false)
  const safeSrc = safeHttpUrl(src)
  if (failed || !safeSrc) {
    return <span className="avatar fallback" aria-hidden="true">{initials(name)}</span>
  }
  return (
    <img
      className="avatar"
      src={safeSrc}
      alt=""
      onError={() => setFailed(true)}
    />
  )
}
