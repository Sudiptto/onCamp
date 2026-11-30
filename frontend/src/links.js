// Links in the page come from Instagram data and an AI. React 18 still renders
// href="javascript:..." (it only warns), so every link from data goes through this first.
export function safeHttpUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return undefined
  try {
    const url = new URL(value.trim())
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : undefined
  } catch {
    return undefined
  }
}
