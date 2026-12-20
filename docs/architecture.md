# Architecture

Annalakshmi coordinates Sunday cooking, pickup, and delivery to homeless
shelters for Sewa Seattle. This document describes how the system is put
together and why. For entities see [data-model.md](data-model.md); for
the API contract see [api.md](api.md); for hosting see
[deployment.md](deployment.md).

**Together We Serve Better** — the architecture goal is boring,
maintainable technology that a mixed team (including high-school
contributors) can run, test, and extend, while protecting family data.

## System diagram

```mermaid
flowchart TB
    subgraph clients["Clients"]
        APP["Mobile app<br/>Expo React Native (TypeScript)<br/>iOS + Android"]
        WA["Volunteer's WhatsApp"]
        SOCIAL["Public signup links<br/>Facebook / Instagram / WhatsApp posts"]
    end

    subgraph backend["Backend (Django + DRF)"]
        API["REST API<br/>/api/v1/ + OpenAPI /api/schema/"]
        AUTH["OTP auth<br/>WhatsApp code, DRF token"]
        SCHED["Scheduling service<br/>fair offers, alternates,<br/>waitlist, reminders"]
        NOTIFY["Notification service<br/>WhatsApp templates"]
        IMPORT["Past-meals import<br/>dedupe, conflicts, approval"]
    end

    subgraph data["Data & infrastructure"]
        PG[("PostgreSQL<br/>all app data")]
        REDIS[("Redis<br/>cache; future task queue")]
        MEDIA[("Media storage<br/>meal / party photos")]
    end

    META["WhatsApp Cloud API<br/>(Meta)"]
    COORD["Coordinators<br/>(Django admin / app)"]

    APP -->|HTTPS, token auth| API
    SOCIAL -->|deep link| APP
    WA <-->|OTP, offers, reminders,<br/>Yes/No replies| META
    META <-->|send API + webhooks| NOTIFY
    META <--> AUTH
    API --> AUTH
    API --> SCHED
    SCHED --> NOTIFY
    API --> IMPORT
    API --> PG
    SCHED --> PG
    API --> REDIS
    API --> MEDIA
    COORD --> API
```

## Components

### Mobile app (`mobile/`)

- Expo React Native, TypeScript, one codebase for iOS and Android.
- Screens: WhatsApp OTP sign-in, family profile (finish-later fields),
  shelter choice, my offers (accept / decline / pick an alternate),
  cooking-party card, delivery run status, menus, photos, recognition,
  awards.
- Talks only to the REST API; holds a DRF auth token in secure device
  storage. No secrets in the bundle (`EXPO_PUBLIC_*` is public).
- Deep links from social signup posts open the app (or the store /
  web fallback) with the shelter/campaign pre-filled. See
  [deployment.md](deployment.md#domain-and-deep-links).
- Brand: Sewa Seattle + Annalakshmi, deep purple / maroon / gold /
  cream, tagline "Together We Serve Better", from a single theme file.

### Backend (`backend/`)

- Django + Django REST Framework on PostgreSQL, Redis for caching (and
  as the future background-task broker).
- **Auth:** phone-number identity. `POST /api/v1/auth/otp/request` sends
  a one-time code via WhatsApp; `auth/otp/verify` exchanges it for a DRF
  token. No passwords, no SMS fallback. A console OTP provider prints
  codes to logs for local development only.
- **Scheduling service:** the heart of the app. Generates Sunday shifts
  per shelter, offers them fairly to family units (target 2–3
  cook+delivery services per family per year), handles Yes/No plus up to
  3 alternates, waitlist promotion, cooking-party joins, and the
  1-month / 1-week reminder + replacement flow.
- **Notification service:** sends WhatsApp template messages (offers,
  reminders, waitlist/party updates, recognition) and processes inbound
  webhook replies (Yes/No, alternate choice). All sends go through one
  module so templates, opt-outs, and rate limits are handled in one
  place. See [whatsapp-setup.md](whatsapp-setup.md).
- **Import service:** past-meals import with de-duplication, conflict
  detection, and coordinator approval before records count.
- **OpenAPI:** schema at `/api/schema/`, browsable docs UI alongside it
  (see [api.md](api.md)). The schema is generated from the code, so it
  cannot drift from the implementation.
- **Admin:** Django admin for coordinators (shelters, shifts, imports,
  award review) until/unless in-app coordinator tools replace it.

### Data stores

| Store | Holds | Notes |
| --- | --- | --- |
| PostgreSQL | Users, families, members, shelters, shifts, offers, parties, menus, delivery runs, photos metadata, recognition, awards, imports, OTP challenges | Single source of truth; see [data-model.md](data-model.md) |
| Redis | Cache; reserved for background tasks | Not a source of truth — must be safe to flush |
| Media storage | Meal/party photos | Local volume in dev; object storage (S3-compatible) in staging/prod — see [deployment.md](deployment.md) |

### External services

- **WhatsApp Cloud API (Meta):** OTP delivery, offer/reminder template
  messages, inbound replies via webhook. The provider is selected by
  environment (`WHATSAPP_PROVIDER`, WhatsApp credentials), so dev/CI never
  message real people.
- **Apple / Google:** app distribution via EAS Build/Submit; push
  notifications are optional and secondary to WhatsApp.

## Key flows

### Sign-in (WhatsApp OTP only)

```mermaid
sequenceDiagram
    participant V as Volunteer (app)
    participant API as Backend API
    participant WA as WhatsApp Cloud API
    V->>API: POST /auth/otp/request {phone}
    API->>WA: Send OTP template message
    WA-->>V: Code arrives on WhatsApp
    V->>API: POST /auth/otp/verify {phone, code}
    API-->>V: DRF token + profile state
    V->>API: GET /auth/me (Authorization: Token …)
```

Codes are short-lived, attempt-limited, and stored hashed. Rate-limit
requests per phone and per IP. There is deliberately no SMS or password
fallback; a volunteer who loses WhatsApp access is helped by a
coordinator (identity re-verification), not by a weaker login path.

### Fair shift offers

1. Coordinators define shelters (starting five: Porchlight, Helen's
   Place, Auburn Shelter, Friends of Youth, Sophia's Way) and generate
   Sunday shifts for a season.
2. The scheduler ranks eligible family units per shelter — fewest
   services in the rolling window first, respecting the 2–3/year target,
   recent declines, and shelter preference — and creates offers.
3. Each offer is sent on WhatsApp (and shown in-app) with the date,
   shelter, menu/party details, **Yes / No**, and **up to 3 alternate
   dates**. Replying on WhatsApp and tapping in the app hit the same
   offer state machine.
4. Declines and expiries free the slot for the next family or the
   waitlist. Acceptances create/attach a cooking party and a delivery
   run.
5. Reminders at ~1 month and ~1 week; a late dropout triggers the
   replacement flow (waitlist + nearby families first).
6. New volunteers from social links who cannot be placed within
   3 months join the waitlist or request to join a party; the host
   accepts before any address is shared. Joining counts as a service.

The exact fairness ranking is a product decision owned by coordinators;
keep it in one service module with tests, and record *why* each offer
was made (inputs snapshot) so coordinators can answer "why us / why not
us?" fairly.

### Recognition and awards

After a delivery, coordinators (or the host) add photos and generate a
recognition post naming the serving families (minors only with guardian
consent — see [privacy.md](privacy.md)). Posts carry public signup
links. Awards are computed per shelter over a rolling 12-month window:
top 5 families Platinum, next 10 Gold, the rest Silver. Award
computation must be reproducible from service records, including
approved imported past meals.

## Multi-program tenancy

One deployment hosts many **Programs**. A program owns its shelters,
volunteer families, supervisors, and WhatsApp/Facebook/Instagram
channel config (supervisor-editable in-app, tokens Fernet-encrypted).
The program — not the city — is the isolation boundary: one city can
have several programs with different supervisors/volunteers, fully
isolated; cross-program API access returns 404. Queries, serializers,
and permissions scope by the caller's programs (membership,
supervision, or shelter coordination); global admin sees all, and
anonymous/legacy access falls back to the default Sewa Annalakshmi
program. Sends resolve channel config program-first, then deployment
env, then console/dry-run (see
[configuration.md](configuration.md)). Signup links encode the
program slug so joiners land in the right program.

## Environments

| Environment | Purpose | Data | OTP / WhatsApp |
| --- | --- | --- | --- |
| Local dev | Building features | Seed/demo (fictional) | Console provider |
| CI | Tests, typecheck | Ephemeral test DB | Console / fakes |
| Staging | Pre-release checks, template testing | Seed/demo only | WhatsApp test number |
| Production | Real volunteers | Real data | WhatsApp production number |

Never copy production data into dev/staging. See
[deployment.md](deployment.md) for hosting and
[privacy.md](privacy.md) for data rules.

## Background and scheduled work

Reminders (1 month / 1 week), offer expiry, waitlist promotion, and
award recomputation are time-based. The backend may run these as Django
management commands on a scheduler (cron / host scheduler) first, and
adopt Celery + Redis later when volume or reliability demands it.
`docker-compose.yml` therefore includes Redis but no worker service yet;
add one when the backend adopts a task queue, and record the decision
here.

## Scaling notes

- Starting scale is small (five shelters, Sunday cadence). A single
  backend instance + managed Postgres is enough; do not over-engineer.
- The design scales by adding shelters/families as data, not code.
  Watch: WhatsApp messaging limits/tiers, photo storage growth, and
  scheduler fairness as family counts grow.
- Stateless API + token auth means horizontal scaling is available when
  needed; keep file uploads in object storage, not on the app server.

## Decisions log

Record significant decisions here (or as ADRs in `docs/adr/`) with date
and reasoning. Current standing decisions:

- **Monorepo** (`backend/` + `mobile/` + root docs/tooling): one PR can
  change API and app together; path-filtered CI keeps it fast.
- **Django + DRF + PostgreSQL + Redis; Expo React Native TypeScript.**
- **WhatsApp OTP only** — no passwords, no SMS fallback.
- **Family is the scheduling unit** (2–3 services/year), not the
  individual.
- **License not yet chosen** — see
  [license-decision.md](license-decision.md).
- **Hosting not yet chosen** — options compared in
  [deployment.md](deployment.md); pick against the criteria there.
