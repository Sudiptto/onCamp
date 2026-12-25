# Events API

Base URL: `http://localhost:5000/api`. The React calendar requests these routes
through Vite's `/api` proxy. They read the configured database, not mock data.
Signed-out visitors receive a teaser (see `_anon_preview` in `app/api/routes.py`) plus
`locked_count`, `locked_free_food`, `locked_dates` and `locked_events` placeholders;
`/events/archive` requires sign-in (see [AUTH.md](AUTH.md)).

| Route | Purpose |
|---|---|
| `GET /events` | All upcoming or ongoing dated events, ordered by start time. |
| `GET /events/filter` | Upcoming or ongoing events filtered by range and/or club. |
| `GET /events/archive` | Dated events from the past 120 days plus upcoming events, including the archive table. |

`/events/filter` accepts `range`: `1w`, `2w` (default), `1m`, `semester`
(120 days), or `all`. The endpoints `/events/filter` and `/events/archive` accept
an optional positive integer `club_id`. Invalid values return 400.
For the public calendar, `/events/filter?include_recent=1` also includes events
from the previous seven calendar days, including rows in the archive. The
default is `include_recent=0`; other values return 400. The full 120-day
archive still requires sign-in.
Ranges include the indicated number of calendar days after today. Dates and
times use the campus clock, `America/New_York`.

An event without an end time stays upcoming until the end of its start day.
Events without a start date are not displayed. Finished events are excluded
from upcoming results even if the archive job has not yet run.
Posts discovered only after their events have ended are not currently saved,
so the recent calendar cannot display those missed events.

## Response

```json
{
  "range": "2w",
  "count": 1,
  "events": [{
    "id": 12,
    "event_id": "post:123456",
    "club_id": "1",
    "club_name": "Hunter Coding Club",
    "club_link": "https://www.instagram.com/hunter_coding/",
    "club_pfp": null,
    "event_name": "Intro to Git Workshop",
    "event_link": null,
    "free_food": true,
    "date": "2026-10-07",
    "start_time": "17:00",
    "end_time": null,
    "start_datetime": "2026-10-07T17:00:00",
    "location": "Hunter North 1001",
    "post_link": "https://www.instagram.com/p/example/",
    "status": "active",
    "status_note": null
  }],
  "limited": false,
  "locked_count": 0
}
```

`status` is `active`, `needs_confirmation`, `changed` or `cancelled`. Anything but
`active` comes with a `status_note` that points users at the club's post, and
`post_link` is where they can check. A cancelled event is still returned so saves
don't vanish, with `free_food` forced to `false`, but it is left out of the signed-out
teaser and the stats count. A `changed` note lists the old and new details, for example
"This event has changed. Date: Fri, Dec 4 → Sat, Dec 5." On a combined card (co-hosts), any
host's post can change it, but it is `cancelled` only when every host says so. One club
cancelling gives `needs_confirmation`. Events only change
status when `EVENT_CHANGE_MODE=live`, see `.env.example`.

`id` is the integer primary key of an upcoming `events` row. Save and unsave
send that number to `/api/saved-events`. It is `null` once the event has moved
to the archive. `club_id` and `event_id` are strings for the frontend.
Instagram post IDs keep `event_id` stable when events move to the archive. For
a manually created event without a post ID, `event_id` is based on its table
and row ID and can change on archival. `club_pfp`, `event_link`, `end_time`, `location`,
and `post_link` can be `null`. `limited` and `locked_count` report events
hidden by the signed-out access rule.
