import { useEffect, useMemo, useRef, useState } from 'react'

import { fetchClubOptions, fetchEvents, fetchStats } from './api'
import AccountMenu from './components/auth/AccountMenu'
import AuthForm from './components/auth/AuthForm'
import ClubDirectory from './components/ClubDirectory'
import ClubsView from './components/ClubsView'
import DateEventsSidebar from './components/DateEventsSidebar'
import EventDetail from './components/EventDetail'
import FoodTodayPopup from './components/FoodTodayPopup'
import RecentSignInsBanner from './components/RecentSignInsBanner'
import RecentSignInsPill from './components/RecentSignInsPill'
import FoodView from './components/FoodView'
import SignupNudge, { useSignupNudge } from './components/SignupNudge'
import HomeView from './components/HomeView'
import QuickFilters from './components/QuickFilters'
import SavedEventsPanel from './components/SavedEventsPanel'
import TabBar from './components/TabBar'
import { downloadIcsEvents } from './calendar'
import { isCancelled } from './eventStatus.js'
import { allowCalendarAction, allowRegisterAction } from './calendarAccess'
import { lockedForDate, neighborDates, pillText } from './dateJump'
import { useAuth } from './context/AuthContext'
import {
  countFoodThisWeek,
  hostedBy,
  matchesQuickFilter,
  moreFromClub,
  sameClub,
  sortEvents,
  summarizeClubs,
} from './filters.js'
import { foodThisWeek, foodToday, hookCopy, markShownToday, shownToday, weekCopy, weekQualifies } from './foodToday'
import {
  markRecentBannerShown, markRecentShown, recentBannerShownToday, recentShownThisVisit, recentSignInsText,
} from './recentSignIns'
import { listSaved, toggleSaved } from './savedEvents'
import {
  closestDate,
  formatLongDate,
  formatShortDate,
  monthLabel,
  monthMatrix,
  toISODate,
} from './dates'

const RANGES = [
  { id: '1w', label: '1 week' },
  { id: '2w', label: '2 weeks' },
  { id: '1m', label: '1 month' },
  { id: 'semester', label: 'Semester' },
  { id: 'all', label: 'All' },
]

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

const LOCKED_EVENT_PROMPT = "To view this event, sign up free. It takes one tap with Google, and you'll see every event on campus."
const UNLOCK_PROMPT = "It's free. Sign up with Google to see every event, including all the free food."
const formatCount = (n) => (n >= 1000 ? `${n / 1000}K+` : `${n}+`)

export default function App() {
  // re-render every minute so "Starting in 45 min" doesn't go stale
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60000)
    return () => clearInterval(timer)
  }, [])
  const today = toISODate(now)

  const [tab, setTab] = useState('home')
  const previousTab = useRef('home')
  const clubsCount = useRef(null)
  const [quick, setQuick] = useState('all')
  const [detail, setDetail] = useState(null)
  const [mode, setMode] = useState('upcoming')
  const [range, setRange] = useState('2w')
  const [clubId, setClubId] = useState('')
  const [clubs, setClubs] = useState([])
  const [clubsError, setClubsError] = useState('')
  const [payload, setPayload] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [cursor, setCursor] = useState(() => {
    const start = new Date()
    return { year: start.getFullYear(), month: start.getMonth() }
  })
  const [selected, setSelected] = useState(today)
  const [savedEvents, setSavedEvents] = useState([])
  const [savedLoading, setSavedLoading] = useState(false)
  const [savedLoadError, setSavedLoadError] = useState(false)
  const [savedOnly, setSavedOnly] = useState(false)
  const [saveError, setSaveError] = useState('')
  const savedOnlyRef = useRef(false)
  savedOnlyRef.current = savedOnly
  const foodOnly = quick === 'food'
  const includeRecent = tab === 'calendar' && mode === 'upcoming'
  const { user, authLoading } = useAuth()
  const nudge = useSignupNudge(user, authLoading)
  const [stats, setStats] = useState(null)
  useEffect(() => {
    fetchStats().then(setStats).catch(() => {})  // the counter is optional, so ignore errors
  }, [])
  const [authFormOpen, setAuthFormOpen] = useState(false)
  const [authPrompt, setAuthPrompt] = useState('')

  // "People signed in recently" pill, signed-out only, once per visit
  const [recentPill, setRecentPill] = useState('')
  const recentPillChecked = useRef(false)
  useEffect(() => {
    if (recentPillChecked.current || authLoading || !stats) return
    recentPillChecked.current = true
    if (user || !stats.users_recently || recentShownThisVisit()) return
    markRecentShown()
    setRecentPill(recentSignInsText(stats.users_recently, formatCount))
  }, [authLoading, stats, user])

  // Scrolled past the header while the pill is up: show the same text as a banner, once a day
  const [recentBanner, setRecentBanner] = useState('')
  const mastheadRef = useRef(null)
  useEffect(() => {
    if (!recentPill || !mastheadRef.current || recentBannerShownToday(today)) return undefined
    const watcher = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) return
      markRecentBannerShown(today)
      setRecentBanner(recentPill)
      watcher.disconnect()
    })
    watcher.observe(mastheadRef.current)
    return () => watcher.disconnect()
  }, [recentPill, today])

  // Back at the top the pill is visible again, so drop the banner
  useEffect(() => {
    if (!recentBanner || !mastheadRef.current) return undefined
    const watcher = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setRecentBanner('')
    })
    watcher.observe(mastheadRef.current)
    return () => watcher.disconnect()
  }, [recentBanner])

  // Two free-food pop-ups for signed-out visitors, each once per day. On Home: "Free food at 5 PM, but you
  // find out at 7 PM", after the first events load (so the times come from today's real free food).
  // On the Food tab: the weekly count (further down, with the tab effect).
  const [foodPopup, setFoodPopup] = useState(null)
  const foodChecked = useRef(false)
  useEffect(() => {
    if (foodChecked.current || authLoading || loading || !payload) return
    foodChecked.current = true
    if (user || tab !== 'home' || shownToday(today, 'hook')) return
    markShownToday(today, 'hook')
    setFoodPopup(hookCopy(foodToday(payload.events, payload.locked_events ?? [], now)))
  }, [authLoading, loading, payload, user, tab, today, now])
  useEffect(() => {
    if (user) setFoodPopup(null)
  }, [user])

  function openSignIn(message = '') {
    setAuthPrompt(message)
    setAuthFormOpen(true)
  }

  // Archive and Saved both need an account. Drop back to the public calendar on sign-out.
  useEffect(() => {
    if (authLoading || user) return
    setSavedOnly(false)
    setSavedEvents([])
    setSavedLoading(false)
    setSavedLoadError(false)
    setSaveError('')
    if (mode === 'archive') setMode('upcoming')
  }, [authLoading, user, mode])

  useEffect(() => {
    if (!user) return undefined
    let cancelled = false
    setSavedLoading(true)
    setSavedLoadError(false)
    listSaved()
      .then((events) => {
        if (!cancelled) setSavedEvents(events)
      })
      .catch((err) => {
        if (!cancelled) {
          setSavedLoadError(true)
          setSaveError(err.message)
        }
      })
      .finally(() => {
        if (!cancelled) setSavedLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [user])

  useEffect(() => {
    if (authLoading) return undefined
    let cancelled = false
    setClubsError('')
    fetchClubOptions({ includeArchive: Boolean(user), includeRecent })
      .then((list) => {
        if (!cancelled) setClubs(list)
      })
      .catch((err) => {
        if (!cancelled) {
          setClubs([])
          setClubsError(`Could not load club filters: ${err.message}`)
        }
      })
    return () => {
      cancelled = true
    }
  }, [authLoading, user?.id, includeRecent])

  useEffect(() => {
    if (authLoading) return undefined
    let cancelled = false
    setLoading(true)
    setError('')
    fetchEvents({ mode, range, clubId, includeRecent })
      .then((data) => {
        if (cancelled) return
        setPayload(data)
        if (savedOnlyRef.current) return
        const focus = closestDate(data.events, today)
        const [year, month] = focus.split('-').map(Number)
        setCursor({ year, month: month - 1 })
        setSelected(focus)
      })
      .catch((err) => {
        if (!cancelled) {
          setPayload(null)
          setError(err.message)
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [mode, range, clubId, today, authLoading, user?.id, includeRecent])

  const allEvents = payload?.events ?? []
  const savedIds = useMemo(
    () => new Set(savedEvents.map((event) => event.event_id)),
    [savedEvents],
  )
  const sourceEvents = savedOnly ? savedEvents : allEvents
  const events = sourceEvents.filter((event) => {
    if (!matchesQuickFilter(event, quick, now)) return false
    if (savedOnly && clubId && !hostedBy(event, clubId)) return false
    return true
  })
  const foodCount = allEvents.filter((event) => event.free_food).length
  const byDate = useMemo(() => {
    const grouped = new Map()
    for (const event of events) {
      const dayEvents = grouped.get(event.date) ?? []
      dayEvents.push(event)
      grouped.set(event.date, dayEvents)
    }
    return grouped
  }, [events])

  // archive and saved aren't "what's on now" views, so they skip the happening-today stuff
  const live = mode === 'upcoming' && !savedOnly
  const sortedEvents = sortEvents(events)
  const foodEvents = sortEvents(sourceEvents.filter((event) => event.free_food))
  const clubRows = summarizeClubs(allEvents, clubs, today)
  const selectedClub = clubId ? clubs.find((club) => sameClub(club.id, clubId)) : null
  const relatedEvents = detail ? moreFromClub(allEvents, detail) : []

  const weeks = monthMatrix(cursor.year, cursor.month)

  function focusDate(iso) {
    const [year, month] = iso.split('-').map(Number)
    setSelected(iso)
    setCursor({ year, month: month - 1 })
  }

  // On phones the sidebar sits below the calendar, so a day tap changes content that is offscreen. Instead of
  // moving the page for the user, a small pill appears above the tab bar and scrolls down only when tapped.
  const sidebarRef = useRef(null)
  const calendarRef = useRef(null)
  const [pillArmed, setPillArmed] = useState(false)
  const [sidebarInView, setSidebarInView] = useState(true)
  const [tabBarHeight, setTabBarHeight] = useState(76)

  const prefersReducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

  // Opening the Food tab is the best moment to ask. First choice is the weekly count pop-up (more than 2
  // free food events this week, once a day). Otherwise the older "more free food is hiding" nudge, so
  // nobody gets both. Leaving Home closes the Home pop-up.
  const weekChecked = useRef(false)
  useEffect(() => {
    if (tab === 'home') return
    setFoodPopup(null)
  }, [tab])
  useEffect(() => {
    if (tab !== 'food') return
    if (!user && !authLoading && payload && !weekChecked.current && !shownToday(today, 'week')) {
      const week = foodThisWeek(payload.events, payload.locked_events ?? [], now)
      if (weekQualifies(week)) {
        weekChecked.current = true
        markShownToday(today, 'week')
        setFoodPopup(weekCopy(week))
        return
      }
    }
    if (!weekChecked.current && payload?.locked_free_food) nudge.trigger('food')
  }, [tab, payload, user, authLoading, today, now, nudge.trigger])

  function pickDate(iso) {
    focusDate(iso)
    setPillArmed(true)
  }

  // The pill sits right above the tab bar, whose height changes with font scale and the home-indicator inset.
  useEffect(() => {
    const tabBar = document.querySelector('.tab-bar')
    if (!tabBar || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(() => setTabBarHeight(Math.round(tabBar.getBoundingClientRect().height)))
    observer.observe(tabBar)
    return () => observer.disconnect()
  }, [])

  // The sidebar counts as seen once 120px of it clears the tab bar, so a sliver at the edge gets a pill.
  useEffect(() => {
    const sidebar = sidebarRef.current
    if (tab !== 'calendar' || !sidebar || typeof IntersectionObserver === 'undefined') return undefined
    const observer = new IntersectionObserver(
      ([entry]) => setSidebarInView(entry.isIntersecting),
      { rootMargin: `0px 0px -${tabBarHeight + 120}px 0px` },
    )
    observer.observe(sidebar)
    return () => observer.disconnect()
  }, [tab, tabBarHeight])

  function showSidebar() {
    const sidebar = sidebarRef.current
    if (!sidebar) return
    sidebar.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
    sidebar.focus({ preventScroll: true })
  }

  function backToCalendar() {
    const calendar = calendarRef.current
    if (!calendar) return
    calendar.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
    calendar.querySelector('.day.is-selected')?.focus({ preventScroll: true })
  }

  function toggleSavedView() {
    if (!user) {
      openSignIn('Sign in with Google to save events and see them here.')
      return
    }
    const next = !savedOnly
    setSavedOnly(next)
    if (!next) return
    const visible = savedEvents.filter((event) => {
      if (foodOnly && !event.free_food) return false
      if (clubId && !hostedBy(event, clubId)) return false
      return true
    })
    if (visible.length) focusDate(closestDate(visible, today))
  }

  function showAllSaved() {
    setQuick('all')
    setClubId('')
    setMode('upcoming')
    setSavedOnly(true)
    if (savedEvents.length) focusDate(closestDate(savedEvents, today))
  }

  // gate for the calendar buttons
  function onCalendarAction(click) {
    return allowCalendarAction(user, click, openSignIn)
  }

  // gate for the Register links
  function onRegisterAction(click) {
    return allowRegisterAction(user, click, openSignIn)
  }

  async function onToggleSave(event) {
    if (!user) {
      openSignIn('Sign in with Google to save this event.')
      return
    }
    if (event.id == null) return
    setSaveError('')
    try {
      setSavedEvents(await toggleSaved(event, savedIds.has(event.event_id)))
      setSavedLoadError(false)
    } catch (err) {
      setSaveError(err.message)
    }
  }

  function selectQuick(next) {
    setQuick(next)
    if (next !== 'food' || tab !== 'calendar') return
    const upcomingFood = allEvents.filter((event) => event.free_food)
    if (upcomingFood.length) focusDate(closestDate(upcomingFood, today))
  }

  function pickClub(id) {
    setClubId(String(id))
    setTab('home')
  }

  function openDirectory() {
    if (tab !== 'directory') previousTab.current = tab
    setTab('directory')
  }

  function closeDirectory() {
    setTab(previousTab.current)
    clubsCount.current?.focus()
  }

  function shiftMonth(offset) {
    const next = new Date(cursor.year, cursor.month + offset, 1)
    setCursor({ year: next.getFullYear(), month: next.getMonth() })
  }

  const viewLabel = savedOnly
    ? 'All Saved Calendar Events'
    : mode === 'archive'
      ? 'Past semester'
      : RANGES.find((item) => item.id === range)?.label
  const viewLoading = savedOnly ? savedLoading : loading
  const viewError = savedOnly ? (savedLoadError ? 'Saved events unavailable.' : '') : error

  const lockedFood = payload?.locked_free_food ?? 0
  const unlockBanner = payload?.limited && !savedOnly && (
    <div className="unlock-banner" role="note">
      <span>
        <span aria-hidden="true">🔒 </span>
        <strong>{payload.locked_count} more event{payload.locked_count === 1 ? '' : 's'}</strong>
        {lockedFood > 0 ? <>, including <strong>{lockedFood} with free food</strong>,</> : ''} are waiting.
        {' '}Sign up free to see everything.
      </span>
      <button type="button" onClick={() => openSignIn(UNLOCK_PROMPT)}>
        Sign up free
      </button>
    </div>
  )

  const selectedEvents = byDate.get(selected) ?? []
  const neighbors = neighborDates(byDate.keys(), selected)
  const lockedCount = savedOnly ? 0 : lockedForDate(payload, allEvents, selected)
  const dayEmptyLabel = savedOnly
    ? 'No saved events on this date.'
    : quick !== 'all' || clubId
      ? 'No events on this date match your filters.'
      : 'No events on this date.'

  const emptyText = savedOnly
    ? 'No saved events yet.'
    : foodOnly || tab === 'food'
      ? 'No free food in this view.'
      : 'No events in this view.'

  const showFilters = tab !== 'clubs' && tab !== 'directory'

  return (
    <div className="page">
      <header className="masthead" ref={mastheadRef}>
        <div className="masthead-inner">
          <p className="eyebrow">Hunter College</p>
          <div className="brand">
            <img src="/logo.svg" alt="" width="72" height="72" />
            <h1>onCamp</h1>
          </div>
          <p className="lede"><strong>Where Campus Happens</strong></p>
          {stats && (
            <ul className="site-stats" aria-label="onCamp at a glance">
              <li className="site-stats-action">
                <button ref={clubsCount} type="button" onClick={openDirectory}>
                  <strong>{stats.clubs}</strong> clubs
                </button>
              </li>
              <li><strong>{stats.upcoming_events}</strong> upcoming events</li>
              {stats.users_milestone && (
                <li><strong>{formatCount(stats.users_milestone)}</strong> people signed in</li>
              )}
            </ul>
          )}
          <div className="masthead-account">
            <AccountMenu onSignIn={() => openSignIn()} />
          </div>
        </div>
        {recentPill && <RecentSignInsPill text={recentPill} onDone={() => setRecentPill('')} />}
      </header>

      <TabBar active={tab} onChange={setTab} />

      <main className="shell">
        {(tab === 'home' || tab === 'calendar') && <QuickFilters value={quick} onChange={selectQuick} />}

        {showFilters && (
          <details className="more-filters">
            <summary>More filters</summary>
            <section className="toolbar" aria-label="Event filters">
              <div className="mode-switch" role="group" aria-label="Which events">
                <button
                  type="button"
                  aria-pressed={!savedOnly && mode === 'upcoming'}
                  onClick={() => { setSavedOnly(false); setMode('upcoming') }}
                >
                  Upcoming
                </button>
                <button
                  type="button"
                  aria-pressed={!savedOnly && mode === 'archive'}
                  onClick={() => {
                    if (!user) {
                      openSignIn('Sign in with Google to browse past events.')
                      return
                    }
                    setSavedOnly(false)
                    setMode('archive')
                  }}
                >
                  Archive
                </button>
                <button type="button" aria-pressed={savedOnly} onClick={toggleSavedView}>
                  Saved{user && savedEvents.length ? ` ${savedEvents.length}` : ''}
                </button>
              </div>

              {mode === 'upcoming' && (
                <div className="range-switch" role="group" aria-label="Time range">
                  {RANGES.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      aria-pressed={range === item.id}
                      onClick={() => setRange(item.id)}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}

              <label className="club-filter">
                Club
                <select value={clubId} onChange={(event) => setClubId(event.target.value)}>
                  <option value="">All clubs</option>
                  {clubs.map((club) => (
                    <option key={club.id} value={club.id}>
                      {club.name}
                    </option>
                  ))}
                </select>
              </label>
            </section>
          </details>
        )}

        {showFilters && clubId && (
          <button type="button" className="club-pill" onClick={() => setClubId('')}>
            {selectedClub?.name ?? 'Club'} ✕
          </button>
        )}

        {showFilters && savedOnly && (
          <div>
            <div className="saved-panel-actions">
              <button type="button" className="saved-panel-all" onClick={() => setSavedOnly(false)}>
                Back to all events
              </button>
              {savedEvents.length > 0 && !savedLoading && !savedLoadError && (
                <button type="button" className="saved-panel-action" onClick={() => downloadIcsEvents(savedEvents)}>
                  Export saved events (.ics)
                </button>
              )}
            </div>
            {savedEvents.length > 0 && !savedLoading && !savedLoadError && (
              <p className="saved-export-help">Download, then import into Google Calendar.</p>
            )}
          </div>
        )}

        {showFilters && (
          <p className={`status-line${savedOnly ? ' is-saved' : ''}`}>
            {viewLoading && 'Loading events…'}
            {!viewLoading && viewError && viewError}
            {!viewLoading && !viewError && `${events.length} ${events.length === 1 ? 'event' : 'events'} · ${viewLabel}${!savedOnly && foodCount && !foodOnly ? ` · ${foodCount} with free food` : ''}`}
          </p>
        )}
        {tab !== 'directory' && clubsError && <p className="status-line" role="alert">{clubsError}</p>}

        {tab === 'home' && (
          <>
            {unlockBanner}
            {saveError && <p className="empty" role="alert">{saveError}</p>}
            {user && !savedOnly && (
              <SavedEventsPanel
                events={savedEvents}
                loading={savedLoading}
                error={savedLoadError}
                onOpen={setDetail}
                onViewAll={showAllSaved}
              />
            )}
            {!loading && !error && sortedEvents.length === 0 && <p className="empty">{emptyText}</p>}
            <HomeView
              events={sortedEvents}
              now={now}
              live={live}
              title={live ? 'Upcoming' : viewLabel}
              onOpen={setDetail}
              savedIds={savedIds}
              onToggleSave={onToggleSave}
              lockedEvents={user || savedOnly || quick !== 'all' ? [] : (payload?.locked_events ?? [])}
              onSignIn={() => openSignIn(LOCKED_EVENT_PROMPT)}
            />
          </>
        )}

        {tab === 'food' && (
          <>
            {unlockBanner}
            {saveError && <p className="empty" role="alert">{saveError}</p>}
            {!loading && !error && foodEvents.length === 0 && <p className="empty">{emptyText}</p>}
            <FoodView
              events={foodEvents}
              weekCount={countFoodThisWeek(sourceEvents, now)}
              live={live}
              now={now}
              onOpen={setDetail}
              savedIds={savedIds}
              onToggleSave={onToggleSave}
              lockedFood={user ? [] : (payload?.locked_events ?? []).filter((event) => event.free_food)}
              onSignIn={() => openSignIn(UNLOCK_PROMPT)}
            />
          </>
        )}

        {tab === 'clubs' && <ClubsView clubs={clubRows} onPick={pickClub} />}
        {tab === 'directory' && <ClubDirectory onBack={closeDirectory} />}

        {tab === 'calendar' && (
          <>
          {unlockBanner}
          {saveError && <p className="empty" role="alert">{saveError}</p>}
          <div className="layout">
            <section className="calendar" aria-label="Month calendar" ref={calendarRef}>
              <div className="calendar-nav">
                <button type="button" onClick={() => shiftMonth(-1)} aria-label="Previous month">
                  ‹
                </button>
                <h2>{monthLabel(cursor.year, cursor.month)}</h2>
                <button type="button" onClick={() => shiftMonth(1)} aria-label="Next month">
                  ›
                </button>
                <button type="button" className="today-button" onClick={() => pickDate(today)}>
                  Today
                </button>
              </div>

              <div className="calendar-grid-scroll">
                <div className="weekday-row">
                  {WEEKDAYS.map((day) => (
                    <span key={day}>{day}</span>
                  ))}
                </div>

                <div className="weeks">
                  {weeks.map((week) => (
                    <div key={toISODate(week[0])} className="week">
                      {week.map((date) => {
                        const iso = toISODate(date)
                        const dayEvents = byDate.get(iso) ?? []
                        const hasFood = dayEvents.some((event) => event.free_food)
                        const hasSaved = dayEvents.some((event) => savedIds.has(event.event_id))
                        const dayLocked = savedOnly ? 0 : (payload?.locked_dates?.[iso] ?? 0)
                        const outside = date.getMonth() !== cursor.month
                        return (
                          <button
                            key={iso}
                            type="button"
                            className={[
                              'day',
                              outside ? 'is-outside' : '',
                              iso === today ? 'is-today' : '',
                              iso === selected ? 'is-selected' : '',
                              hasFood ? 'has-food' : '',
                              hasSaved ? 'has-saved' : '',
                            ].filter(Boolean).join(' ')}
                            aria-pressed={iso === selected}
                            onClick={() => pickDate(iso)}
                          >
                            {/* Visible event names stay in the button's name so voice control can use them. */}
                            <span className="sr-only">{formatLongDate(iso)}</span>
                            <span className="day-top" aria-hidden="true">
                              <span className="day-number">{date.getDate()}</span>
                            </span>
                            {dayEvents.some((event) => !isCancelled(event)) && (
                              <span className={hasFood ? 'day-dot is-food' : 'day-dot'} aria-hidden="true" />
                            )}
                            <span className="day-chips">
                              {dayEvents.slice(0, 2).map((event) => (
                                <span key={event.event_id} className={['day-chip', event.free_food && 'is-food', isCancelled(event) && 'is-cancelled'].filter(Boolean).join(' ')}>
                                  {event.free_food && (
                                    <svg className="day-chip-icon" viewBox="0 0 24 24" aria-hidden="true">
                                      <path d="M6 3v7a2 2 0 0 0 4 0V3M8 12v9M17 3c-2 2-3 5-3 8h3v10" />
                                    </svg>
                                  )}
                                  {event.event_name}
                                </span>
                              ))}
                              {dayEvents.length > 2 && (
                                <span className="day-more" aria-hidden="true">+{dayEvents.length - 2}</span>
                              )}
                              {dayLocked > 0 && (
                                <span className="day-more is-locked" aria-hidden="true">🔒 {dayLocked}</span>
                              )}
                            </span>
                            <span className="sr-only">
                              {`, ${dayEvents.length} ${dayEvents.length === 1 ? 'event' : 'events'}${hasFood ? ', free food' : ''}${hasSaved ? ', saved' : ''}${dayLocked ? `, ${dayLocked} more after you sign up` : ''}`}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  ))}
                </div>
              </div>
            </section>

            <DateEventsSidebar
              ref={sidebarRef}
              date={selected}
              events={selectedEvents}
              now={now}
              loading={viewLoading}
              error={viewError}
              emptyLabel={dayEmptyLabel}
              neighbors={neighbors}
              lockedCount={lockedCount}
              lockedEvents={savedOnly || user ? [] : (payload?.locked_events ?? []).filter((event) => event.date === selected)}
              onOpen={setDetail}
              savedIds={savedIds}
              onToggleSave={onToggleSave}
              onJump={focusDate}
              onSignIn={() => openSignIn(LOCKED_EVENT_PROMPT)}
              onBackToCalendar={backToCalendar}
            />
          </div>

          {pillArmed && !sidebarInView && !detail && (
            <button
              type="button"
              className="date-pill"
              style={{ bottom: `calc(${tabBarHeight}px + 12px)` }}
              aria-label={`Show ${pillText(selectedEvents.length, formatShortDate(selected))}`}
              onClick={showSidebar}
            >
              {pillText(selectedEvents.length, formatShortDate(selected))} <span aria-hidden="true">↓</span>
            </button>
          )}
          </>
        )}
      </main>

      {detail && (
        <EventDetail
          key={detail.event_id}
          event={detail}
          now={now}
          saved={savedIds.has(detail.event_id)}
          related={relatedEvents}
          onClose={() => setDetail(null)}
          onToggleSave={onToggleSave}
          onCalendarAction={onCalendarAction}
          onRegisterAction={onRegisterAction}
          onOpen={setDetail}
        />
      )}
      {authFormOpen && <AuthForm message={authPrompt} onClose={() => setAuthFormOpen(false)} />}
      {recentBanner && !authFormOpen && !detail && (
        <RecentSignInsBanner text={recentBanner} onDone={() => setRecentBanner('')} />
      )}
      {foodPopup && !authFormOpen && !detail && (
        <FoodTodayPopup
          copy={foodPopup}
          onSignIn={() => { setFoodPopup(null); openSignIn('Sign in with Google to save events and add them to your calendar.') }}
          onDismiss={() => setFoodPopup(null)}
        />
      )}
      {nudge.active && !foodPopup && !authFormOpen && !detail && (
        <SignupNudge id={nudge.active} onSignIn={() => openSignIn(UNLOCK_PROMPT)} onDismiss={nudge.dismiss} />
      )}
    </div>
  )
}
