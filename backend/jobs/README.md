# Scheduled Jobs

`jobs/` contains scheduler-facing entrypoints. `function_app.py` defines Azure Functions timers for semester discovery and coordinated activity/event sweeps. The timers run only when the Function App is deployed and configured.

## Coordinated activity and event sweep (Azure Functions)

The timer wakes every 10 minutes (`0 */10 * * * *`) and processes up to 10 due clubs across all colleges, oldest due first. Each club is due 3 days after a successful active check, or 180 days after an inactive check. These are per-club intervals, not a simultaneous sweep: backlog, failures, or host downtime can delay a check. Monitor the function's duration, failures and backlog; this bounded sequential worker is not an unlimited-throughput queue.

Each due club gets one LurkAPI post-page fetch per sweep attempt, normally one credit. The newest post determines activity, and the same response is used for event extraction if the club is active; the coordinated sweep does not call HikerAPI. It processes at most the newest 12 posts and never fetches a second page. For clubs without a checkpoint, it only analyzes posts from the past 90 days. If more pages exist and the page does not reach the checkpoint (or the 90-day cutoff), a warning identifies the club because unprocessed posts may be skipped permanently when the checkpoint advances. Gap detection assumes the provider's page tail is chronological even if pinned posts lead the page. Malformed pages fail the club; provider retries and later sweep attempts can incur additional requests or charges.

New posts are processed oldest first. On extraction or temporary fetch failure the club is due again in one hour; successfully processed posts remain checkpointed. Missing/private accounts receive the existing 30-day backoff. Failures are logged and cause the timer invocation to fail. Archived clubs are not automatically restored; archiving deletes their live and archived events.

The extractor reads captions first and supports one event per post. When a caption leaves out whether it's an event, the date, the time, or the place, and the post has an image, `jobs/post_extraction/flyer.py` reads the flyer: it downloads up to 3 images from Instagram's CDN, decodes QR codes locally with zxing-cpp, and asks a cheap vision model (`deepseek-flash` by default, `gemini-2.5-flash-lite` as an optional fallback) for the missing fields. Caption details always win; the flyer only fills gaps. A Google Form QR becomes the event's form link and other QR links are added to the description. If every vision provider fails, the caption result is used and the scan continues. Try it by hand with `python -m jobs.post_extraction.flyer path/to/flyer.jpg`.

When vision runs, conflicting date, time or location values are logged as possible
caption/flyer mismatches and counted in `flyer_mismatches`. Location wording
differences can cause false positives. Caption values still win, and a flyer end
time is not combined with a conflicting caption start. Complete captions do not
invoke vision, so their mismatches cannot be detected.

Flyer images, captions, and decoded QR text are sent to the configured external
vision provider; this is not local-only processing. Images are downloaded over
HTTPS from the configured CDN allowlist without redirects, bounded in size,
resized, and re-encoded without metadata before transmission. Treat extra
`FLYER_IMAGE_HOSTS` and provider base URLs as trusted administrator settings;
do not allow untrusted users to configure them. The manual flyer CLI accepts
arbitrary HTTPS image hosts and local files and must only be used with trusted
input. Set `FLYER_VISION_ENABLED=0` to disable image transmission in scheduled
scans. Model results and mismatch warnings are probabilistic, not a guarantee
against misleading images or prompt injection.

Flyer tests: `python -m pytest jobs/tests/test_flyer.py -v` runs offline. `FLYER_LIVE_TESTS=1 python -m pytest jobs/tests/test_flyer_live.py -v -s` calls each configured provider (add `FLYER_LIVE_IMAGE=path` to try a real flyer).

Remaining gaps: Events announced and held between sweeps, inactive clubs that post before their 180-day recheck, and events whose details appear only in video frames or past the third carousel slide can be missed. Each club is only checked every 3 days, so a change made right before an event can also be missed. The site tells people to verify with the club's Instagram page.

## Combining posts about the same event

Clubs post one event more than once, and co-hosts each post it too. Each new post goes through a funnel
(`app/services/event_matching.py`), and the AI only sees what's left at the end:

1. The database returns that college's events on the same day (indexed range query).
2. Cheap rules drop what can't be the same event: start times more than 30 minutes apart, clearly different rooms,
   different numbers in the title ("Part 1" and "Part 2"). A post with no time also needs a similar name plus the same
   room or a mention of the other club, and if it could belong to two different times it stays on its own.
3. Cheap rules keep what looks related: a similar name, the same room, or a post naming the other club. At most 8.
4. One DeepSeek call (`duplicate_prompt.md`) gets the club's own same-day events (is this a reminder?) and the
   survivors from other clubs (is this a co-host?). Most posts have nothing left and cost no call.

A reminder is merged into the club's original as before. A co-host match saves the new event with the same
`group_key`, and the site shows the group as one card with every host and post. Nothing is deleted. No answer (AI
error, bad reply, "not sure") means the event shows on its own. Instagram collab posts (one post id on two accounts)
add the second club to `event_cohosts` without asking the AI. To undo a bad group, set `group_key` to null.

Building names and campus names used by the room check live in `app/college_config.py`, per college.

### Setup on an existing database

Production doesn't create or change tables on startup. Run this once from `backend` before deploying:

```
python add_event_groups.py
```

The web app needs `SELECT` on `event_cohosts`. The sweep needs `SELECT` and `INSERT` on it.

## Semester club discovery (Azure Functions)

`function_app.py` defines an Azure Functions timer trigger for `jobs.club_discovery.semester_refresh.run_semester_discovery()`. It runs at **12:00 UTC on January 5 and August 5** (`0 0 12 5 1,8 *`). This is a semester-aligned twice-yearly schedule, not an exact 180-day interval. `run_on_startup` is disabled so deploying or restarting the Function App does not unexpectedly trigger a paid discovery run.

Each run queries every row in the `colleges` table, discovers and classifies that college's seed account following graph, then syncs approved clubs into the database. Newly added supported colleges are included once they have a `College` row with a seed account. The classification cache is stored in the `oncamp-discovery-cache` Blob container, so repeat semester runs don't reclassify unchanged accounts. `AzureWebJobsStorage` is used both by the timer host and this cache.

The first full discovery should be started manually after deploying and testing the Function App; the next scheduled run is the next January 5 or August 5. Configure `DATABASE_URL` to persistent Postgres, `APP_ENV=production`, `SECRET_KEY`, `HIKERAPI_ACCESS_KEY`, `LURK_API_KEY`, and `DEEPSEEK_API_KEY` in Function App settings. The Function App also needs `AzureWebJobsStorage` pointing to its Storage account. Do not rely on the local SQLite fallback or commit `local.settings.json`.

Use a separate, least-privilege database login for the scheduler rather than
expanding the public API login's permissions. The sweep needs access to clubs,
activity, checkpoints, events and archives, including `SELECT` and `DELETE` on
`saved_events` for ORM bookmark cleanup and `USAGE` on sequences used for inserts.
The sweep-only role does not have everything needed for semester discovery:
grant `INSERT` on `clubs` and `USAGE` on `clubs_id_seq` before enabling discovery.

Before publishing, inspect the actual package for secrets, local databases, virtual
environments, and sample data. For a clean deployment, stage only the tracked
`app/` and `jobs/` source (excluding tests), `function_app.py`, `host.json`,
`requirements.txt`, `sync_clubs.py`, and `sync_club_activity.py` in a separate
directory, including the prompt files under `jobs/`. Publish that directory with
`func azure functionapp publish <app-name> --python --build remote`. Do not
publish local settings. Verify that both timers are disabled before deploying
and confirm they are discovered and disabled afterward.

Existing PostgreSQL databases created with the earlier models must widen the profile-image URL columns; `create_all()` does not alter existing tables:

```sql
ALTER TABLE clubs ALTER COLUMN profile_pic_url TYPE text;
ALTER TABLE archived_clubs ALTER COLUMN profile_pic_url TYPE text;
```

## Club discovery

`jobs/club_discovery.run()` performs one Hunter or college-USG refresh:

1. Resolve the configured USG seed account.
2. Walk the paginated following graph.
3. Keep public accounts and normalize the raw fields.
4. Return the raw public following result and refresh metadata.

AI classification runs separately under `jobs/ai/` after discovery. The current discovery job does not classify clubs or determine activity.

Example manual invocation:

```powershell
cd backend
.\venv\Scripts\python.exe discover_clubs.py --college hunter
```

Run the discovery and AI-filter stages together for a college:

```powershell
cd backend
.\venv\Scripts\python.exe run_full_pipeline.py --college hunter
```

The semester timer wraps discovery, classification, and database synchronization for each college.

## Activity check

`jobs/activity_check.run()` splits `clubs.json` into active and inactive clubs. For each club it makes one `/gql/user/medias` call (`flat=true`), takes the newest post (by timestamp, since pinned posts can lead the grid), and buckets it:

- last post within 90 days: `active`, recheck every 3 days
- 91 days to 2 years old, or no posts: `inactive`, recheck every 180 days (about once a semester)
- over 2 years old: `archived`; the club moves to the `archived_clubs` table (its events are deleted) and `sync_clubs.py` will not re-add it

The activity pipeline writes a JSON result. `run_due_activity_checks.py` selects
due database clubs and persists their results in `club_activity`. Clubs without
an Instagram user ID cannot be checked and are counted separately.
Discovery and AI classification are intended to run about once per semester.

```powershell
cd backend
.\venv\Scripts\python.exe run_activity_check.py --limit 5   # cheap sample (default 5)
.\venv\Scripts\python.exe run_activity_check.py --all       # every club, one API call each
```

## Post extraction (events)

`run_post_extraction.py` is the standalone manual post scanner. It writes fetched raw responses to local files. The coordinated sweep above uses LurkAPI for both activity and posts without writing those raw files.

A no-database trial lives in `run_lurk_post_pilot.py`. It writes `backend/data/lurk/` (gitignored) and appends credit/token rows to [docs/lurkapi-post-migration.md](../../docs/lurkapi-post-migration.md). Re-running without `--refresh` uses the local cache and spends 0 Lurk credits. `--analyze` sends only the newest caption to DeepSeek.

```powershell
cd backend
.\venv\Scripts\python.exe run_lurk_post_pilot.py --username hunter_bsa --analyze
```

- Active clubs are scanned every 3 days (`--due`, picked by `club_post_checkpoints.checked_at`).
- Each club has a checkpoint (newest post id and date processed), so successfully processed posts are not normally sent to the AI again.
- Only events that have not happened yet (compared to the job's launch time, campus time) are saved to `events`. Past or undated events are skipped.
- At the start of every run, finished events move from `events` to `archived_events`.

```powershell
cd backend
python run_post_extraction.py --due --college hunter --limit 5
python run_post_extraction.py --username hunter_bsa --count 3
```

That command spends 1 Lurk credit per club. The local pilot above is the cheaper way to check one handle first.

## Manual end-to-end sequence

The commands below are legacy manual alternatives, not the coordinated timer.
Running both incurs separate HikerAPI and LurkAPI calls. All active clubs use
the same three-day interval; there is no separate daily tier for the most active clubs. The
180-day activity-check interval is approximate, not tied to academic semester
dates. Archived clubs are not automatically rechecked or restored.

With the root `.env` configured and dependencies installed, run the following
from `backend/`. Discovery still calls HikerAPI. Post extraction calls LurkAPI (1 credit per club) and DeepSeek.

```powershell
# Once per database, or when college configuration changes.
python seed_colleges.py

# Discovery and AI classification; explicitly select the output used by sync_clubs.
python run_full_pipeline.py --college hunter --output-dir data
python sync_clubs.py --college hunter --input data/clubs.json

# Check every due database club and update activity status and next-check times.
python run_due_activity_checks.py --college hunter --all

# Fetch posts from due active clubs, extract events, and archive finished events.
python run_post_extraction.py --due --college hunter
```

Run the last two commands in that order on each manual refresh. Without `--all`,
the activity check only processes five clubs by default. Post extraction reads
the newest three posts per club by default; `--count` can increase this up to
12, so a busy club may have older posts missed between scans. Failed scans need
attention and a retry. The event API and calendar show only events successfully
stored in the same configured database; an empty database gives an empty
calendar. See [Events API](../docs/EVENTS_API.md).
