// calendar actions need an account
export const CALENDAR_SIGN_IN_MESSAGE = 'Sign in with Google to add events to your calendar.'

// true means go ahead and add it
export function allowCalendarAction(user, click, openSignIn) {
  if (user) return true
  // stop the link from opening
  click?.preventDefault()
  openSignIn(CALENDAR_SIGN_IN_MESSAGE)
  return false
}
