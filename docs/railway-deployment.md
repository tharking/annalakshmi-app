# Railway deployment guide

Decision (Kamal, Dec 20, 2026): **Railway Pro**, no custom domain until
the deployment is tested end-to-end with actual users. The backend
runs on the Railway-generated `*.up.railway.app` subdomain first;
adding a domain later is a config change (`PUBLIC_BASE_URL`,
`DJANGO_ALLOWED_HOSTS`), never a code change. See
[configuration.md](configuration.md) and [deployment.md](deployment.md).

Legend: **[Kamal]** = only Kamal can do it (account, payment, approvals).
**[Muse]** = Muse does it after access exists. **[Either]**.

## What gets created

One Railway **project** (`annalakshmi`) with two **environments**:

| Environment | Purpose | Data | WhatsApp |
| --- | --- | --- | --- |
| `staging` | Test deploys end-to-end with real users on demo data | Seed/demo only | Console (codes in logs) until Meta test number |
| `production` | Real volunteers, created only after staging validates | Real, backed up | Real WABA via per-program config |

Services in each environment:

| Service | Source | Notes |
| --- | --- | --- |
| `backend` | GitHub repo, Root Directory `backend`, Dockerfile | `backend/railway.toml`: pre-deploy migrations, `/healthz/` healthcheck |
| `Postgres` | Railway Postgres plugin | Provides `DATABASE_URL` reference variable |
| `Redis` | Railway Redis plugin | Provides `REDIS_URL`; shared cache for rate limits |
| `cron-reminders` | Same repo/image, cron schedule | Daily `send_reminders`; see Cron below |
| `cron-auto-scheduling` | Same repo/image, cron schedule | Daily `run_auto_scheduling` (offer expiry + eligible-family scan); see Cron below. Telemetry retention: add a daily cron (or extend an existing one) running `python manage.py cleanup_telemetry` to delete diagnostics older than 90 days |
| `web` | GitHub repo, Root Directory `mobile`, `Dockerfile.web` | Expo web export + same-origin `/api` proxy to backend; see Step 4b |

Staging first. Production is a copy of staging with its own database,
secrets, and `APP_ENVIRONMENT=production` — never shared values.

## Step 1 — Account and workspace [Kamal]

1. Sign up at railway.com with the **organisation** email if one exists
   (otherwise Kamal's, and transfer/rename later — record the owner).
2. Create a **workspace** named e.g. `Sewa Seattle`. Upgrade the
   workspace to **Pro** ($20/mo, includes $20 of usage, unlimited seats).
3. Workspace → Billing: add payment method, set a **usage/spending
   limit** (suggested hard limit $60/mo to start; alert at $40).
4. Workspace → Members: invite a second admin as soon as one is named.
   At least two admins, always, so the project survives people leaving.
5. Connect GitHub when prompted and grant access to
   `tharking/annalakshmi-app` only.

Only Kamal can do this step: account creation, payment, GitHub
authorisation. Everything after can be Muse driving with Kamal
approving, or Kamal following this guide.

## Step 2 — Project and staging environment [Either]

1. New Project → name `annalakshmi`. Railway creates a `production`
   environment by default; rename it to `staging` for now (we add a
   real production environment later), or keep both and work in
   `staging`.
2. In `staging`: **+ New → Database → PostgreSQL**, then
   **+ New → Database → Redis**.
3. **+ New → GitHub Repo → `tharking/annalakshmi-app`** → service name
   `backend`. In service Settings:
   - **Root Directory:** `backend` (Dockerfile COPY paths assume this;
     Railway then reads `backend/railway.toml` automatically).
   - **Networking → Generate Domain.** This creates the
     `*.up.railway.app` URL and injects `RAILWAY_PUBLIC_DOMAIN`.
     The app derives `PUBLIC_BASE_URL`, `ALLOWED_HOSTS`, and CSRF
     origins from it — no domain variables to set by hand.
   - Deploy trigger: auto-deploy on push to `main` for staging.

## Step 3 — Staging environment variables [Either]

Service `backend` → Variables. Reference variables use Railway's
`${{Service.VARIABLE}}` syntax so credentials never get copied by hand.

Generate secrets locally (never commit, never paste into chat/docs):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(64))"   # DJANGO_SECRET_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # PROGRAM_SECRETS_ENCRYPTION_KEY
```

Copy-paste list for staging (fill the two generated secrets):

```ini
APP_ENVIRONMENT=staging
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=<generated above>
PROGRAM_SECRETS_ENCRYPTION_KEY=<generated above; back it up in a password manager>
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}
WHATSAPP_PROVIDER=console
MEDIA_STORAGE_BACKEND=local
MEDIA_ROOT=/data/media
CORS_ALLOWED_ORIGINS=http://localhost:8081,http://localhost:19006
```

Notes:

- `PORT` is injected by Railway; the Dockerfile binds gunicorn to it.
- `RAILWAY_PUBLIC_DOMAIN` is injected once a domain is generated; do
  not set `PUBLIC_BASE_URL`/`DJANGO_ALLOWED_HOSTS` by hand on staging.
  When a custom domain arrives, set both explicitly.
- `WHATSAPP_PROVIDER=console` on staging: no real messages; OTP codes
  appear in the backend service logs (`[whatsapp:console] ...`).
  Use demo phone numbers only — codes in logs are readable by anyone
  with Railway access.
- Photos: attach a **Volume** to `backend` mounted at `/data`
  (Settings → Volumes) so `MEDIA_ROOT=/data/media` survives redeploys.
  Staging only. Production uses S3-compatible object storage
  (`MEDIA_STORAGE_BACKEND=s3` + `AWS_*` vars, see configuration.md) —
  volumes are single-service and not a backup.
- Static files are served by WhiteNoise from the image; nothing to set.

## Step 4 — First deploy and verify [Either]

Push to `main` (or Deploy in the dashboard). The pre-deploy command
runs migrations; the healthcheck waits on `/healthz/`.

Verify, in order:

```bash
curl https://<staging-domain>/healthz/
# {"status": "ok", "database": "ok"}

curl https://<staging-domain>/api/v1/programs/sewa-annalakshmi/signup/
# 404/empty until seeded — proves API + DB routing works
```

Seed demo data and create an admin — no CLI or shell needed. The
container entrypoint migrates on every start, and when
`BOOTSTRAP_STAGING=true` it also runs `bootstrap_staging`
(seed_demo + admin from env; refuses to run in production):

1. Backend service → Variables, add:
   `BOOTSTRAP_STAGING=true`, `BOOTSTRAP_ADMIN_PHONE=+1...`,
   `BOOTSTRAP_ADMIN_PASSWORD=<generated, stored in password manager>`.
2. Redeploy. Logs show the seed summary and "Admin created".
3. **Unset all three variables and redeploy again** so the admin
   password does not stay in the environment.

Railway CLI alternative, if installed and authenticated:
`railway run --service backend python manage.py seed_demo`.

Then check: `/admin/` login over HTTPS, signup endpoint lists the five
shelters, OTP request for a demo number (`+15550100002`) with the code
read from service logs, OTP verify returns a token. Point the mobile
app at `https://<staging-domain>/api/v1` (`EXPO_PUBLIC_API_BASE_URL`)
for end-to-end testing with actual users.

## Step 4b — Web frontend service (staging) [Either]

Actual-user testing needs a browser link, not just the API.

1. In `staging`: **+ New → GitHub Repo → `tharking/annalakshmi-app`**
   → service name `web`. Settings: **Root Directory:** `mobile`
   (Railway reads `mobile/railway.toml`, which builds
   `mobile/Dockerfile.web`).
2. Variables: `BACKEND_URL=https://backend-staging-62aabd55.up.railway.app`
   (runtime; update if the backend domain changes). Build defaults
   in the Dockerfile already set `EXPO_PUBLIC_API_BASE_URL=/api/v1`
   (relative — the web server proxies `/api` to `BACKEND_URL`, so
   no CORS config is needed) and
   `EXPO_PUBLIC_APP_ENVIRONMENT=staging`.
3. **Networking → Generate Domain**, deploy, open the domain.
   Sign-in shows a clearly-labelled staging card with demo
   shortcuts (+15550100002, +15550100001, +15550100005; remove
   once real data replaces demo accounts). No WhatsApp is sent
   yet: while WhatsApp is not connected, the backend returns
   `staging_demo_code` for **any** number when
   `APP_ENVIRONMENT=staging`, and the staging web build shows and
   prefills it (Kamal, Dec 20, 2026). Anyone with the staging
   link can therefore sign in as any number: share it with
   testers only, never publicly, and turn this off by connecting
   WhatsApp / moving to production. Production and local
   (non-DEBUG) never receive a code in the response (tested).
   Codes stay hashed at rest with the same expiry/attempt limits.
4. Production web (later): same service shape with
   `EXPO_PUBLIC_APP_ENVIRONMENT=production` build arg and the
   production `BACKEND_URL`; demo card/code disappear.

## Step 5 — Cron services [Either]

Railway cron = a service with a cron schedule that runs, exits, and is
billed only while running.

1. Duplicate the `backend` service (same repo, Root Directory
   `backend`, same variables — use shared/reference variables so
   secrets are defined once per environment).
2. Rename to `cron-reminders`. Settings → **Cron Schedule:**
   `0 16 * * *` (daily 16:00 UTC = 08:00 PST; Railway cron is UTC).
   **Start Command:** `python manage.py send_reminders`.
   Remove its public domain; it serves no traffic.
3. Duplicate the backend service again as `cron-auto-scheduling`
   (same variables, no public domain). Settings → **Cron Schedule:**
   `30 16 * * *` (daily 16:30 UTC, after reminders). **Start
   Command:** `python manage.py run_auto_scheduling`. This expires
   stale offers (3 days, or Signup passed), then scans families
   with auto-scheduling explicitly enabled whose one-week-after-
   last-party date has arrived and offers each the next open Signup
   at their main shelter (generating Signups 12 weeks ahead there).
   Off-by-default families are never scanned. `--dry-run` reports
   counts and sends nothing; the log line carries counts/reasons
   only, no names or numbers.

## Step 6 — Production environment [Kamal approves, Either executes]

Only after staging validates end-to-end with actual users:

1. Duplicate the `staging` environment as `production` (Railway
   environment duplication copies service config; databases are new).
2. Production variables differ: `APP_ENVIRONMENT=production` (turns on
   fail-loud validation), **fresh** `DJANGO_SECRET_KEY` and
   `PROGRAM_SECRETS_ENCRYPTION_KEY`, `WHATSAPP_PROVIDER=program`
   (supervisors connect their own WhatsApp in-app; see
   [meta-connect.md](meta-connect.md)). Until a program's WhatsApp
   is connected, sign-in codes fail loudly with an error in the app
   (no silent console fallback), so connect WhatsApp before inviting
   volunteers. `MEDIA_STORAGE_BACKEND=s3`
   with bucket credentials, no volume, no seed data.
3. Production deploys: manual approval or deploy on release tag —
   not every push to `main`. Staging keeps auto-deploy.
4. Backups: enable Railway Postgres backups/snapshots, and test a
   restore into staging before real volunteers depend on it.
5. Custom domain when ready: add domain in Networking, set
   `PUBLIC_BASE_URL=https://api.<domain>` and
   `DJANGO_ALLOWED_HOSTS=api.<domain>`; update Meta webhook/redirect
   URLs and mobile `EXPO_PUBLIC_API_BASE_URL`. Nothing else changes.

## Costs (Dec 2026 pricing)

Railway Pro $20/mo includes $20 usage; usage is RAM $10/GB-mo,
CPU $20/vCPU-mo, volume $0.15/GB-mo, egress $0.05/GB.

| Setup | Estimate |
| --- | --- |
| Staging only (backend + Postgres + Redis + cron, light use) | ~$20/mo (mostly the Pro minimum) |
| Staging + production | ~$25–40/mo |
| Domain (later) | ~$15/year |

Set the spending limit in Step 1 so a bug or traffic spike cannot
produce a surprise bill.

## Blockers / open items

- GitHub upload of the Railway-prep commit needs Kamal's bootstrap
  paste (integration cannot push); Railway deploys from GitHub, so
  this lands before Step 2's first deploy.
- `cron-auto-scheduling` service must be created in the Railway
  dashboard (Step 5); the command exists and is tested, but no
  schedule runs it until the service is added.
- Meta app / WhatsApp number / templates: not needed for staging
  console mode; required before production messaging.
- App-store builds come after backend validation (Kamal, Dec 20).
