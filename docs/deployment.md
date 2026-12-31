# Deployment

How Annalakshmi gets from this repo to real volunteers. **No hosting
provider had been chosen when this was written** — this document
compares options and gives the criteria. **Decision (Dec 20, 2026):
Railway Pro, Railway subdomain first, custom domain later.** The
step-by-step guide is [railway-deployment.md](railway-deployment.md). Prices and free
tiers change often; check current pricing before deciding, and do not
quote numbers from this doc.

Every choice below — host, domain, accounts, pages — is configuration,
not code. See [configuration.md](configuration.md) for the full matrix
of environment variables and where each is set.

## What needs hosting

| Piece | Needs |
| --- | --- |
| Backend (Django + DRF) | HTTPS web service running the `backend/` Docker image (gunicorn), environment variables/secrets, scheduled jobs (reminders, offer expiry) |
| PostgreSQL | Managed database with automated backups; the single source of truth |
| Redis | Managed Redis for cache / future task queue; safe to lose |
| Media storage | Photos: S3-compatible object storage in staging/prod (not the app server disk) |
| Mobile app | EAS Build + EAS Submit to Apple App Store / Google Play; over-the-air updates via EAS Update for JS-only fixes |
| Domain | e.g. `api.<domain>` for the backend, signup/deep-link domain for social posts |

Scale at launch is small (five shelters, Sunday cadence, hundreds of
families at most). Optimise for **operational simplicity and cost
predictability**, not raw scale.

## Hosting options compared

| Option | Shape | Strengths | Watch-outs |
| --- | --- | --- | --- |
| **Render** | Managed web service + managed Postgres + Redis, deploy from Git/Docker | Very simple, good Django support, preview environments, predictable pricing | Background workers/cron are separate paid services; check region latency |
| **Railway** | Managed services from Docker/Git, Postgres/Redis plugins | Fastest to set up, usage-based pricing, good DX for small teams | Usage billing can surprise; fewer enterprise controls |
| **Fly.io** | Docker containers close to users, Fly Postgres / managed PG options | Flexible, cheap at small scale, good Docker story | More operational knowledge needed; database is more DIY unless using their managed offering |
| **AWS Lightsail** | Cheap VPS + managed database option | Fixed low price, AWS ecosystem, full control | You patch/secure the server; deploys, HTTPS, backups are your job unless scripted |
| **A small VPS** (Hetzner/DigitalOcean/etc.) + Docker Compose | One server running this repo's Compose stack, managed Postgres add-on or on-box | Cheapest, mirrors local dev exactly | You own updates, security, monitoring, backups; bus-factor risk for a volunteer team |

A reasonable default for a volunteer-run charity app is a **managed
platform (Render or Railway)** for backend + Postgres + Redis, object
storage for media, and EAS for mobile — trading a modest monthly bill
for not having a server to babysit. A VPS/Lightsail route is fine if a
named maintainer owns patching, backups, and monitoring. This is a
recommendation framework, not a decision.

### Decision criteria

Score each option against:

1. **Total monthly cost** at launch scale and at 10× families, including
   database, Redis, workers/cron, storage, bandwidth, and backups.
2. **Who operates it** — can a new maintainer deploy, roll back, and
   restore a backup from docs alone?
3. **Backups & restore** — automated Postgres backups, point-in-time
   recovery, and a tested restore procedure.
4. **Secrets management** — encrypted env vars, per-environment values,
   rotation story.
5. **Scheduled jobs** — cron/worker support for 1-month/1-week reminders
   and offer expiry (or Celery beat if adopted).
6. **Regions & latency** — US-West proximity for Seattle volunteers.
7. **Exit cost** — standard Docker + Postgres means we can move; avoid
   provider-specific services that lock in data.
8. **Nonprofit pricing** — ask about charity/nonprofit discounts before
   committing.

Record the final choice, date, and reasoning in
[architecture.md](architecture.md#decisions-log).

## Environments

| Environment | Backend | Database | WhatsApp | Who uses it |
| --- | --- | --- | --- | --- |
| Local | Docker Compose / runserver | Local Postgres | Console OTP | Developers |
| CI | GitHub Actions | Ephemeral Postgres service | Fakes/console | Every PR |
| Staging | Same provider as prod, smaller | Separate DB, seed data only | Meta test number | Pre-release checks |
| Production | Managed service, HTTPS | Managed Postgres + backups | Production WABA number | Real volunteers |

Rules:

- Separate secrets per environment; staging never holds production
  data or the production WhatsApp token.
- `DJANGO_DEBUG=false` and console OTP disabled outside local dev.
- Migrations run as a release step, before/with deploy, never by hand
  against production without a backup.
- Deploys from `main` (staging automatically, production after a
  manual approval/tag — decide and document the exact trigger).

## Backend deployment checklist

- [ ] Docker image builds from `backend/Dockerfile`; production CMD is
      gunicorn (not `runserver`), static files served correctly.
- [ ] Env vars set from `.env.example` list; secrets in provider secret
      manager (see below).
- [ ] `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`,
      `CSRF_TRUSTED_ORIGINS` locked to real https origins.
- [ ] HTTPS enforced (SSL redirect), HSTS positive, secure
      session/CSRF cookies; boot validation rejects insecure
      values. Health-check endpoint configured with the provider.
- [ ] Scheduled jobs running: offer expiry, 1-month/1-week reminders,
      replacement flow, award recompute (management commands on cron, or
      Celery beat — one mechanism, documented).
- [ ] Media uploads go to object storage; photo URLs are signed or
      otherwise access-controlled per [privacy.md](privacy.md).
- [ ] Logs shipped somewhere searchable, with phone numbers masked and
      no OTP codes/tokens logged.
- [ ] Rollback procedure written down and tried once on staging.

## Postgres, Redis, and media

- **Postgres:** managed instance, automated daily backups minimum,
  point-in-time recovery preferred. Test a restore to staging before
  launch and quarterly after. Connection pooling if the provider offers
  it. Never expose the database publicly.
- **Redis:** managed, password-protected, treated as disposable cache /
  queue. If it is lost, the app must recover (cache rebuild; queued
  reminders re-derived from the database).
- **Media:** S3-compatible bucket, private by default, lifecycle rules
  for orphaned uploads. Public recognition photos are served via signed
  URLs or a deliberate public prefix — decide per privacy doc.

## Secrets management

- All secrets (`DJANGO_SECRET_KEY`, database URL, WhatsApp token/app
  secret, storage keys, EAS/Apple/Google credentials) live in the
  provider's secret manager / GitHub Actions secrets / EAS secrets —
  never in git, never in `.env` files that get shared.
- `.env.example` documents names only. Rotate any secret that was ever
  committed or shared in chat, immediately.
- Least privilege: staging credentials cannot touch production;
  WhatsApp token is a Meta system-user token scoped to the app/WABA.
- Keep a (private) inventory of which secrets exist and who can rotate
  them, so a maintainer leaving does not lock the project out.

## Mobile: EAS Build / Submit

The Expo app ships through **EAS** (Expo Application Services):

1. **Accounts first** (see below): Apple Developer Program and Google
   Play Console, owned by the organisation — not a personal account —
   plus an Expo account for the team.
2. `eas build --platform ios|android` produces store binaries;
   credentials (certificates, keystores) managed by EAS with owner
   access documented.
3. `eas submit` uploads to App Store Connect / Play Console.
   TestFlight + Play internal testing tracks for coordinator/volunteer
   beta before public release.
4. **EAS Update** for JS-only fixes between store releases; native
   changes (new SDK, permissions) need a new store build.
5. App config (`app.config.ts`/`eas.json` in `mobile/`, identity from env — see [configuration.md](configuration.md)): bundle IDs, scheme
   for deep links, version/build numbers bumped per release, privacy
   labels/data-safety forms matching [privacy.md](privacy.md) (phone
   number, name, photos — declare honestly).
6. Store listing: Sewa Seattle + Annalakshmi branding (deep purple /
   maroon / gold / cream), "Together We Serve Better", screenshots with
   fictional data only.

### Developer account needs

| Account | Why | Notes |
| --- | --- | --- |
| Apple Developer Program | iOS distribution, TestFlight, push, universal links | Annual fee; enrol as organisation (needs D-U-N-S / legal entity) — start early, verification takes time |
| Google Play Console | Android distribution, internal testing | One-time fee; organisation account; identity verification |
| Expo (EAS) | Builds, submit, updates | Team account; free tier may suffice, check build-minute limits |
| Meta developer app | WhatsApp Cloud API | See [whatsapp-setup.md](whatsapp-setup.md); business verification required for production messaging |
| Domain registrar + DNS | API + signup/deep-link domains | Organisation-owned, auto-renew, 2FA |

All accounts should be organisation-owned with at least two admins, so
the project survives maintainer changes.

## Domain and deep links

- `api.<domain>` → backend. `join.<domain>` (or `<domain>/join`) →
  public signup landing that deep-links into the app.
- Recognition posts link to signup URLs carrying shelter/campaign
  parameters, e.g. `https://join.<domain>/sophias-way?src=recognition`.
  The landing page must work for people without the app: explain,
  link to stores, and preserve the shelter/campaign through install
  where the platform allows (deferred deep link) or by asking the
  volunteer to confirm shelter on first open.
- iOS Universal Links (`apple-app-site-association`) and Android App
  Links (`assetlinks.json`) served from the signup domain; Expo scheme
  as fallback. Test links from Facebook/Instagram/WhatsApp in-app
  browsers — that is where volunteers will tap them.
- QR codes for flyers/events point at the same signup URLs.

## Backups, monitoring, and incident basics

- **Backups:** automated Postgres backups + media bucket versioning;
  documented, tested restore; backups encrypted and access-controlled
  (they contain personal data).
- **Monitoring:** uptime check on the API health endpoint, error
  tracking (e.g. Sentry) for backend and mobile, alert to a
  maintainer channel. Watch WhatsApp webhook failures and template
  rejection notices from Meta.
- **Audit:** coordinator actions on family data logged; review access
  quarterly (who has admin/production access, remove leavers).
- **Incident runbook (write before launch):** who is paged, how to
  rotate secrets, how to disable WhatsApp sending, how to restore,
  and how volunteers/coordinators are informed. Keep it in a private
  ops doc, not this public repo, if it contains contact details.
