const KEY = 'oncamp_src'
const VALID = /^[a-z0-9_-]{1,32}$/

export function cleanSource(value) {
  const label = String(value ?? '').trim().toLowerCase()
  return VALID.test(label) ? label : null
}

// Remember the first ?src= label a visitor arrives with (poster, board, a name...).
// First one wins, so a later visit from another link doesn't overwrite it.
export function captureSource(search, storage) {
  try {
    storage = storage ?? globalThis.localStorage
    const label = cleanSource(new URLSearchParams(search).get('src'))
    if (label && !storage.getItem(KEY)) storage.setItem(KEY, label)
  } catch {
    // storage can be blocked (private mode, in-app browsers); tracking just skips
  }
}

export function getSource(storage) {
  try {
    storage = storage ?? globalThis.localStorage
    return cleanSource(storage.getItem(KEY))
  } catch {
    return null
  }
}
