# onCamp

[onCamp.app](https://oncamp.app) is a modular campus-events platform designed for colleges. It currently serves Hunter College, helping students find campus events, club activities, and free food in one place.

## Purpose

Club announcements are easy to miss when they are scattered across social media. onCamp collects public club event information, organizes it into a searchable calendar, and highlights free food so students can see what is happening around campus. It is being built as a modular platform that can be configured for different colleges; the current deployment and event data are for Hunter College. Clubs can keep using their existing channels; onCamp provides students with a central place to discover their events.

## General architecture

- **Frontend:** A React application built with Vite. In production, the frontend is served alongside the API from the Azure Container Apps deployment.
- **API:** A Flask application provides event, club, and account endpoints. SQLAlchemy connects it to the production PostgreSQL database.
- **Database:** Supabase hosts PostgreSQL for persistent club, event, and application data. The app connects directly to Postgres; Supabase Auth and the Supabase Data API are not used.
- **Azure hosting and automation:** Azure Container Apps runs the web application. Azure Functions runs scheduled club discovery and activity/event collection jobs; Azure Blob Storage keeps the discovery cache.
- **Data flow:** Background jobs collect public club information and event posts, classify and extract event details, then save them to PostgreSQL. The frontend requests this data from the Flask API and displays it in the campus calendar.
- **Sign-in:** Google provides the sign-in credential; the API verifies it and maintains the app's own session.

The sections below cover local setup, production configuration, and the scheduled jobs in more detail.

## Key goals

- Build a modular discovery pipeline that can find active clubs at different colleges; Hunter College is the current deployment
- Scan club posts daily, detect events and free food mentions using AI, and extract structured info (date, time, location)
- Present everything in a simple UI students can actually use — upcoming events, what has food, what's happening this week
- Keep infrastructure costs under $5/month and design it to scale to other colleges with minimal changes

## Where it's headed

Start with Hunter, prove the pipeline works, then expand to other CUNY schools and eventually any college. The long-term vision is a lightweight campus activity layer that lives on top of Instagram without requiring clubs to change how they post.

## Repo structure

```text
onCamp/
├── backend/        # Flask + SQLAlchemy API
├── frontend/       # React (Vite) UI
├── .env.example    # copy this to .env and fill in values
├── .gitignore
├── README.md
└── .env            # local secrets (never committed)
```

## Setup

### Prerequisites

- Python 3.11+
- Node 18+
- Git

### 1. Clone and create your environment file

```bash
git clone https://github.com/your-org/onCamp.git
cd onCamp
cp .env.example .env
```

Fill in `.env` with the values shared by the team. Never commit `.env`.

### 2. Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Flask runs at `http://localhost:5000`.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Vite runs at `http://localhost:5173`.

The calendar reads events from the backend database through the `/api` proxy.
Select a date to see its events and open one for details. Saved events can be
exported as an `.ics` file for import into Google Calendar or another calendar.
The public calendar also shows recorded events from the previous seven days;
the longer archive requires sign-in.
Adding an event to Google Calendar or downloading its `.ics` file also
requires sign-in.
The club count opens a directory of active Hunter clubs. `GET /api/clubs`
returns their names, profile images, Instagram handles and links without requiring
sign-in. The browser reuses a successful directory request until the page is
reloaded; the API also permits five minutes of HTTP caching.
The production container serves the built frontend and API on the same origin,
so login does not depend on third-party cookies. To use a separately hosted API,
set `VITE_API_ORIGIN` to its HTTPS origin before building the frontend, and allow
the frontend's exact origin in the backend's `CORS_ORIGINS`. Cross-site sessions
also require secure `SameSite=None` cookies; browsers that block third-party
cookies may still prevent sign-in.
To populate that database, see the manual discovery, activity-check, and post
extraction sequence in [Scheduled Jobs](backend/jobs/README.md). Until a
scheduler is deployed, activity checks and post extraction do not run automatically.
Semester club discovery has an Azure Functions timer entrypoint; it runs only
after that Function App is deployed and configured.

## Environment variables

For local development, keep secrets in `.env` at the project root. In production,
provide secrets at runtime, for example through Azure Key Vault references. Never
hardcode keys in source files.

| Variable | Description |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string using `postgresql+psycopg2://`; required in production. Production uses Supabase's transaction pooler (port `6543`) with `?sslmode=require` |
| `HIKERAPI_ACCESS_KEY` | HikerAPI key for Instagram data |
| `HIKER_BASE_URL` | `https://api.instagrapi.com` |
| `HIKER_FOLLOWING_ENDPOINT` | Current cursor-based following route: `/gql/user/following/chunk` |
| `HIKER_FOLLOWING_FORCE` | `true` skips Hiker's extra privacy check because the page already includes `is_private` |
| `HIKER_PAGE_SIZE` | Requested accounts per following page on the g2 fallback; defaults to `50` |
| `HIKER_MAX_PAGES` | Safety limit for one refresh; defaults to `25` |
| `DEEPSEEK_API_KEY` | DeepSeek API key for club validation |
| `DEEPSEEK_BASE_URL` | DeepSeek OpenAI-compatible API base URL |
| `DEEPSEEK_MODEL` | Cheap model used by the separate AI filter, defaults to `deepseek-chat` |
| `FLYER_VISION_ENABLED` | `0` turns off reading flyer images when a caption is missing details; defaults to `1` |
| `FLYER_VISION_PROVIDERS` | Vision providers to try in order, defaults to `deepseek,gemini`. Providers without a key are skipped |
| `FLYER_DEEPSEEK_MODEL` | DeepSeek model for flyers, defaults to `deepseek-flash` (separate from `DEEPSEEK_MODEL` because older text-only names reject images) |
| `GEMINI_API_KEY` / `FLYER_GEMINI_MODEL` | Optional Google AI Studio key (has a free tier) and model, defaults to `gemini-2.5-flash-lite` |
| `FLYER_IMAGE_HOSTS` | Trusted administrator-configured extra image hosts allowed besides Instagram's CDNs (`cdninstagram.com`, `fbcdn.net`), comma-separated |
| `SEED_ACCOUNT` | Instagram handle to start discovery from (`hunterusg`) |
| `APP_ENV` | Runtime environment (`development`, `production`) |
| `TRUST_PROXY` | `1` behind Azure ingress. The production web server refuses to start without it; jobs only warn |
| `RATELIMIT_DEFAULT` | Per-IP backstop limit, defaults to `120 per minute` (campus Wi-Fi shares IPs, so keep it generous) |
| `CLOUDFLARE_PROXY_CIDRS` | Cloudflare's IP ranges, comma-separated. Only set once traffic goes through Cloudflare |
| `ORIGIN_AUTH_SECRET` | Long random value that Cloudflare sends as `X-Origin-Auth`. When set, requests without it get 403 (except `/api/health`) |
| `EVENTS_CACHE_SECONDS` | Seconds to reuse an events query result per worker, defaults to `30`; `0` turns it off |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | Postgres connections per worker, default `4` / `2`. Supabase's free plan allows 200 pooler clients, which share 15 database connections |
| `GUNICORN_WORKERS` | Worker processes per replica, defaults to `2`. Each one adds memory and up to 6 database connections |

The backend loads the root `.env` before reading its database and other
configuration. If `DATABASE_URL` is unset, development uses local SQLite;
production fails to start. Production does not create database tables on startup.
The Docker image includes the psycopg2 driver, so use the
`postgresql+psycopg2://` URL scheme and require TLS for production PostgreSQL.

### Production database

Production uses Supabase Postgres (free plan, 500 MB). The website and jobs stay on Azure.
Flask connects directly with SQLAlchemy, so keep the Supabase Data API turned off. Supabase
Auth is not used.

`DATABASE_URL` is set in two places, and both must change together: the Container App
secret `database-url` (restart the app afterwards) and the Key Vault secret
`oncamp-jobs-database-url` used by the Function App.

The free plan has no automatic backups. Make one about once a month with `pg_dump`
version 17 or newer, using the session pooler (port `5432`). Backups contain user emails, so
never commit them.

### Same-origin container deployment

Azure Container Apps serves both the built React frontend and Flask API from
one HTTPS origin. Google provides sign-in; the API verifies the Google credential
and creates its own session cookie. Because frontend requests use the same origin,
the session and CSRF protection work without third-party cookies.

For the local `deploy-backend.ps1` helper, sign in with Azure CLI and run
`.\deploy-backend.ps1` from the repository root. The helper is private to the
local checkout and is not included in the repository. It requires a clean `main`
matching `origin/main`, builds and deploys an image, and checks the health
endpoint and security headers. Use `.\deploy-backend.ps1 -WhatIf` to preview.
The helper does not deploy scheduled jobs or change runtime settings.

Build from the repository root, not `backend/`. The Google client ID is public
configuration embedded in the frontend build, not a client secret. Supply the
same Web client ID as the backend's runtime `GOOGLE_CLIENT_ID`:

```powershell
$env:GOOGLE_CLIENT_ID = "your-google-client-id.apps.googleusercontent.com"
docker build -f backend/Dockerfile --build-arg VITE_GOOGLE_CLIENT_ID=$env:GOOGLE_CLIENT_ID -t oncamp .
```

Alternatively, build in Azure Container Registry from the repository root:

```powershell
$env:AZURE_CONTAINER_REGISTRY = "your-registry-name"
az acr build --registry $env:AZURE_CONTAINER_REGISTRY --image oncamp:same-origin --file backend/Dockerfile --build-arg VITE_GOOGLE_CLIENT_ID=$env:GOOGLE_CLIENT_ID .
```

Push or build the image in a registry accessible to the existing Azure Container
App and update the app to use it. Configure its existing production environment variables,
including `GOOGLE_CLIENT_ID`, `SECRET_KEY`, and `DATABASE_URL`, at runtime.
Add the container app's HTTPS origin to the Google OAuth client's authorized
JavaScript origins. Open the container app URL (not the old Static Web Apps URL)
and verify Google login, session persistence, and logout, including with
third-party cookies blocked. The old Static Web Apps deployment continues to use
its separate API origin until independently redirected or retired.

The Dockerfile builds the frontend with a relative API URL and runs Gunicorn as
a non-root user. It does not include scheduled job code; deploy and configure
those jobs separately as described in [Scheduled Jobs](backend/jobs/README.md).
Set `TRUST_PROXY=1` only behind a trusted proxy that appends the client address,
such as Azure Container Apps ingress, so per-IP limits use the rightmost address.

Rate limits use in-process memory: every Gunicorn worker and replica has separate
counters, and restarts reset them. They are not a distributed DDoS defense.
When Cloudflare is configured later, set `CLOUDFLARE_PROXY_CIDRS` to its current
comma-separated IPv4 and IPv6 ranges from
[Cloudflare's IP list](https://www.cloudflare.com/ips/), and keep that list
updated. With `TRUST_PROXY=1`, the app uses `CF-Connecting-IP` only when Azure's
rightmost forwarded address belongs to those ranges. Test the actual ingress chain
before enabling this; otherwise leave the setting empty.

Cloudflare IP ranges are shared across customers, so this check alone does not
authenticate your Cloudflare zone. Protect the origin against direct access and
other Cloudflare customers using an appropriate authenticated origin mechanism.
The existing Azure Container App and the frontend's API origin must both be
configured to use Cloudflare; changing application code alone does not do that.
Event responses depend on the session and are not shared-cacheable.

To block anyone who skips Cloudflare (including other Cloudflare customers, who share the
same IP ranges), set `ORIGIN_AUTH_SECRET` to a long random value and add a Cloudflare
Request Header Transform Rule that sets `X-Origin-Auth` to the same value on every request
to the API hostname. Deploy the rule first, then the setting, or the site returns 403.

#### Cloudflare setup checklist (free plan)

Do these in order. Steps 1–6 are dashboard and Azure settings; no code changes.

1. Add the domain to Cloudflare and switch the registrar's nameservers to the two Cloudflare gives you.
2. In Cloudflare, create a free Origin Certificate (SSL/TLS → Origin Server). In Azure, add the
   domain to the Container App as a custom domain using that certificate. Add the TXT record
   Azure asks for, and a proxied (orange cloud) CNAME pointing to the `*.azurecontainerapps.io` host.
3. SSL/TLS mode **Full (strict)**, and turn on **Always Use HTTPS**.
4. Add the domain to the Google OAuth client's authorized JavaScript origins.
5. Create the `X-Origin-Auth` Transform Rule, then set `ORIGIN_AUTH_SECRET` on the Container App.
   Set `CLOUDFLARE_PROXY_CIDRS` from [cloudflare.com/ips](https://www.cloudflare.com/ips/).
   The old Static Web Apps site calls the Container App directly, so it stops working at this step.
6. Turn on Web Analytics (automatic setup). The CSP already allows its beacon. Optionally add a
   rate limiting rule for `/api/auth/` and test Bot Fight Mode before leaving it on.

## Branch convention

```text
main          # stable
dev           # active development, PRs merge here first
feat/<name>   # feature branches off dev
```

## Architecture notes

This repo intentionally starts with a Hunter-first pipeline while keeping the application model flexible enough to expand beyond Hunter.

- Discovery logic is isolated under the scheduler-ready `backend/jobs/club_discovery/` package.
- Scheduler-ready jobs live under `backend/jobs/`; the semester discovery and coordinated sweep timers are defined in `backend/function_app.py`.
- API routes are registered through a Flask app factory.
- UI components are separated by concern and can be expanded without modifying the data layer.
- The seed account is configurable and can be replaced as the platform expands to other colleges.
- Discovery is a scheduled refresh job, not a user-facing request. `backend/jobs/club_discovery.run()` resolves the seed once, walks the paginated following graph, removes private accounts, and returns a raw refresh summary. AI filtering runs separately through `backend/run_ai_club_filter.py`.
- The semester discovery timer reads supported colleges and seed accounts from the `colleges` table, runs discovery and AI classification, and syncs approved clubs to the database. A separate coordinated timer checks due clubs and extracts events using the same LurkAPI posts; see [scheduled jobs](backend/jobs/README.md).
- The current live route returned 25 accounts per page, so Hunter's 284-account graph took 12 cursor pages in the verified refresh. The result was 259 raw accounts, 25 private accounts skipped, and 234 public accounts written to the clean export.
- Following pages are `UserShort` records. The raw discovery export intentionally stores only `username`, `user_id`, `full_name`, `profile_pic_url`, and `is_private`.
- The AI filter preserves `following.json`, sends only `username`, `user_id`, and `full_name` to DeepSeek, then matches approved IDs back to the original records to produce `clubs.json`.

## Future roadmap

1. Build the discovery pipeline around a configurable seed account.
2. Add post ingestion and AI extraction for event metadata.
3. Persist normalized club and event records.
4. Expose a calendar-oriented frontend for students.
5. Extend the system to new campuses with configurable college settings.
