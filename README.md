# Annalakshmi

**Together We Serve Better**

Annalakshmi is a volunteer coordination app for Sewa Seattle's Signup
cooking, pickup, and delivery service to homeless shelters. Families sign
up once, get offered a fair share of signups over WhatsApp and the
mobile app, cook together (sometimes as a cooking party), and deliver a
meal to a shelter. The app handles the scheduling, reminders, menus,
delivery status, photos, recognition posts, and service awards so
coordinators do not have to run it all from spreadsheets and group chats.

Brand: Sewa Seattle + Annalakshmi. Deep purple, maroon, gold, and cream.

## What it does

- **Multi-program.** Annalakshmi is one program; other groups run
  their own programs (own shelters, volunteers, WhatsApp account,
  Facebook/Instagram pages) on the same deployment. One city can
  have several programs; the program, not the city, is the
  isolation boundary. A Program
  Supervisor manages their program in-app, including channel tokens
  (encrypted, write-only). Signup links carry the program:
  `/signup/<program-slug>`. Volunteers never pick a shelter at
  signup; an organizer sets a family's main shelter when turning on
  auto-scheduling for them.
- **Five starting shelters** (Sewa Annalakshmi program) — Porchlight,
  Helen's Place, Auburn Shelter, Friends of Youth, and Sophia's Way —
  with an add-a-shelter flow so the list can grow without code changes.
- **Mobile + WhatsApp sign-in only.** A one-time code (OTP) is sent to the
  volunteer's WhatsApp number. There are no passwords and no SMS fallback,
  by design. See [docs/whatsapp-setup.md](docs/whatsapp-setup.md).
- **Family registration** (optional, but recommended). A family registers
  as one unit; each member can add name, relationship, and phone, and
  can finish later. One number belongs to exactly one family, and any
  adult number in the family signs into the same family account. No
  Facebook/Instagram IDs are collected. Adults verify their own phone;
  minors are protected and never contacted or displayed directly.
  See [docs/privacy.md](docs/privacy.md).
- **Fair scheduling.** Each family unit is offered roughly 2–3
  cook-and-delivery shifts per year. Auto-scheduling is off by
  default: an organizer (or the family, once an organizer has set
  their main shelter) turns it on, eligibility starts one week after
  the last successful cooking party, and a daily cron offers the
  next open Signup. Confirming a host bundles nearby shelters into
  one cooking party. Offers arrive on WhatsApp with Yes / No and up
  to 3 alternate dates, and expire after 3 days. Reminders go out
  about 1 month and 1 week ahead, with a replacement flow if a
  family has to drop out.
- **Menus, cooking parties, and delivery.** A menu library, a party card
  for each cooking party, and delivery-run tracking from pickup to
  shelter drop-off.
- **Public signup from social links.** Recognition posts carry signup
  links. Signup is minimal: branding, phone number, Go, then the
  WhatsApp code. No shelter pick and no organizer-access flow for
  volunteers. Organizer access changes only in organizer
  Profile > Program settings, which also holds blocked numbers.
  Volunteers can host an open signup, sign up to deliver, or
  request to join an existing signup's cooking party. A host must accept a
  join request before their address is shared, and joining a party
  counts as a service.
- **Recognition and awards.** Recognition posts name the volunteers who
  served. Awards are per shelter on a rolling 12-month window: top 5
  families Platinum, next 10 Gold, the rest Silver.
- **Past-meals import.** Historical meals can be imported with
  de-duplication, conflict detection, and coordinator approval before
  anything counts toward awards.

## Repository map

This is a monorepo. One repo, two apps, shared docs and tooling at the
root.

```text
annalakshmi-app/
├── backend/                 Django + Django REST Framework API (Python)
│   ├── manage.py            Django entry point
│   ├── requirements.txt     Python dependencies
│   └── Dockerfile           Backend container image
├── mobile/                  Expo React Native app (TypeScript, iOS + Android)
│   ├── package.json         Node dependencies and scripts
│   └── app.json             Expo configuration
├── docs/                    Architecture, data model, API, deployment,
│                            WhatsApp setup, and privacy docs
├── .github/                 CI workflows, issue and PR templates
├── AGENTS.md                Rules for AI coding assistants (read first)
├── docker-compose.yml       Local Postgres + Redis + backend
├── Makefile                 Shortcuts for common commands (make help)
├── .env.example             Every environment variable, no real secrets
├── CONTRIBUTING.md          How to contribute (start here if you are new)
└── README.md                This file
```

`backend/` and `mobile/` each have their own README with app-specific
detail. This README covers the whole repo and getting everything running.

## Quickstart

You need **one** of these two paths. Docker is the easier one.

### Path A: Docker (recommended)

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/)
(or Docker Engine + Compose v2) and `make` (pre-installed on macOS/Linux;
on Windows use WSL or run the `docker compose` commands directly).

```bash
cp .env.example .env        # local defaults work as-is; no secrets needed
make up                     # builds and starts Postgres, Redis, backend
make migrate                # create database tables
make seed                   # load demo shelters / families / shifts (see below)
```

Then check the API is alive:

- API root: <http://localhost:8000/api/v1/>
- OpenAPI schema: <http://localhost:8000/api/schema/>
- API docs UI: <http://localhost:8000/api/docs/> (exact path: see
  [docs/api.md](docs/api.md))

Useful while you work:

```bash
make logs                   # follow backend logs
make down                   # stop everything (data volume is kept)
make backend-test           # run backend tests in the container
```

For the mobile app you still need Node (Path B, step 3) — Expo runs on
your machine, not in Docker, so it can talk to your phone/simulator.

### Path B: Local Python + Node (no Docker for the apps)

Prerequisites: Python 3.12+, Node 20 LTS+, and Postgres 16 + Redis 7
running somewhere (Docker just for those two is fine:
`docker compose up -d postgres redis`).

```bash
cp .env.example .env        # then edit DATABASE_URL / REDIS_URL if needed
```

**1. Backend**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo  # demo data; see "Seed / demo data" below
python manage.py runserver  # http://localhost:8000
```

**2. Backend tests and checks**

```bash
cd backend
python manage.py test
python manage.py check
ruff check .                # if ruff is installed / configured
```

**3. Mobile**

```bash
cd mobile
npm install                 # or: npm ci   (once package-lock.json exists)
npx expo start              # scan the QR code with Expo Go, or press i / a
                            # for the iOS Simulator / Android emulator
npm run typecheck           # TypeScript check (also: make mobile-typecheck)
```

> **Phone + local backend:** a physical phone cannot reach
> `localhost:8000` on your laptop. Point the mobile app's API base URL
> (see `mobile/.env.example` / Expo config) at your laptop's LAN IP,
> e.g. `http://192.168.1.20:8000/api/v1/`, and make sure
> `DJANGO_ALLOWED_HOSTS` in `.env` includes that IP or `*` for local dev.

### Signing in during development

There are no passwords. In local development the OTP provider defaults to
**console mode** (`WHATSAPP_PROVIDER=console`): request a code for any phone
number and the code is printed in the backend logs instead of being sent
on WhatsApp. Never enable console mode outside local development.
Production uses the WhatsApp Cloud API; see
[docs/whatsapp-setup.md](docs/whatsapp-setup.md).

**Test numbers:** fictional 555-01XX numbers (e.g. `+1 425-555-0123`)
work in staging/local only. The sign-in code is prefilled with a
clear test label and no WhatsApp message is sent to them, even when
the cloud provider is configured. Production never returns a test
code. Organizers control an explicit test-number list in Setup
settings (default `+15555555555`, the test organizer in seed data);
in production only listed numbers get prefilled codes. Warning:
anyone who knows a listed number can sign in as it, so a listed
organizer number exposes real staging data to anyone with the link.
Use these for demos and UI testing instead of real numbers, and
clear the list before public/production use unless intended.

## Seed / demo data

`make seed` (or `python manage.py seed_demo`) loads fictional demo data:
the five starting shelters, a few invented families, upcoming Signup
shifts, and sample menus — enough to click through every screen and to
exercise offers, parties, and awards.

Rules for seed data:

- **Invented people only.** Never seed real volunteer names, phone
  numbers, dates of birth, addresses, or social IDs — not even "just for
  staging". Use obviously fake data (e.g. `+1 555-0100` numbers).
- Seeding is for local development and demos. It must never run against
  production, and the command should refuse to run when `DJANGO_DEBUG`
  is off.
- If the seed command does not exist yet in your checkout, create demo
  data through the Django admin or API instead, and see
  [CONTRIBUTING.md](CONTRIBUTING.md) for how to add the command.

Real data is loaded by an operator with `import_real_data` from CSV
paths (never committed), idempotently, with a dry-run mode,
`--replace-demo` to remove seeded demo data, and a production
confirmation guard: see [docs/import-real-data.md](docs/import-real-data.md).

## Environment variables

Copy `.env.example` to `.env` and fill in values. `.env` is git-ignored
and must never be committed. The table below is the contract; the backend
reads these names, so keep them in sync when you add one.

| Variable | Used by | Local default | Notes |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | backend | insecure dev value in `.env.example` | Required in staging/prod; generate a long random value, store in the host's secret manager |
| `DJANGO_DEBUG` | backend | `true` | Must be `false` in staging/prod |
| `DJANGO_ALLOWED_HOSTS` | backend | `localhost,127.0.0.1` | Comma-separated hostnames |
| `DATABASE_URL` | backend | `postgres://annalakshmi:annalakshmi@postgres:5432/annalakshmi` | Postgres connection string; host `postgres` is the Compose service name (use `localhost` for Path B) |
| `REDIS_URL` | backend | `redis://redis:6379/0` | Cache / future background tasks (use `localhost` for Path B) |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Compose | `annalakshmi` | Local container only; must match `DATABASE_URL` |
| `WHATSAPP_PROVIDER` | backend | `console` | `console` (dev only, codes in logs) or `cloud` (WhatsApp Cloud API) |
| `OTP_EXPIRY_MINUTES` | backend | `10` | How long a login code stays valid |
| `WHATSAPP_ACCESS_TOKEN` | backend | empty | Meta system-user token; secret |
| `WHATSAPP_PHONE_NUMBER_ID` | backend | empty | From the WhatsApp Business Platform app |
| `WHATSAPP_OTP_TEMPLATE` | backend | backend default | Approved authentication template name for OTP messages |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | backend | empty | WhatsApp Business Account (WABA) ID; needed as template/webhook features land |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | backend | empty | Random string you invent; must match the Meta webhook config (webhook feature) |
| `WHATSAPP_APP_SECRET` | backend | empty | Used to verify webhook signatures; secret (webhook feature) |
| `CORS_ALLOWED_ORIGINS` | backend | local Expo/web origins | Comma-separated; tighten in prod |
| `EXPO_PUBLIC_API_BASE_URL` | mobile | `http://localhost:8000/api/v1` | Public value baked into the app; never put secrets in `EXPO_PUBLIC_*` |

Full comments for each variable live in `.env.example`, and
[docs/configuration.md](docs/configuration.md) is the matrix of every
later choice (host, domain, WhatsApp account, FB/IG pages, store
identity, storage) and which variables control it. WhatsApp values
are explained step by step in
[docs/whatsapp-setup.md](docs/whatsapp-setup.md).

## Documentation

| Doc | What is in it |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Rules for AI coding assistants: hard privacy rules, settled product decisions, setup/test commands. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Branch / PR / review workflow, code style, testing, safeguarding rules. Read this before your first PR. |
| [docs/collaboration.md](docs/collaboration.md) | Collaborative setup checklist: staging/production separation, access and secrets, backups, branch protection, releases, monitoring |
| [docs/architecture.md](docs/architecture.md) | System diagram, components, auth and scheduling flows, key decisions |
| [docs/data-model.md](docs/data-model.md) | Entities, relationships, and state lifecycles (shifts, offers, parties, imports) |
| [docs/api.md](docs/api.md) | REST API contract under `/api/v1/`, auth, errors, examples |
| [docs/configuration.md](docs/configuration.md) | Every later choice (host, domain, WhatsApp, FB/IG, stores, storage) as env config |
| [docs/deployment.md](docs/deployment.md) | Hosting options compared, environments, EAS builds, app stores, backups, monitoring |
| [docs/whatsapp-setup.md](docs/whatsapp-setup.md) | WhatsApp Business Platform setup, templates, webhooks, OTP |
| [docs/privacy.md](docs/privacy.md) | Who sees what, minors, consent, retention, contributor rules |
| [docs/license-decision.md](docs/license-decision.md) | License options — **no license chosen yet**, see the note |

## Contributing

New here, including high-school contributors? Welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md): pick a `good first issue`, branch,
make a small change, run `make check`, open a pull request. Two rules
matter more than any others:

1. **Never commit real volunteer data or secrets** — no real names with
   phone numbers, dates of birth, addresses, tokens, or `.env` files.
2. **Ask early.** A question in an issue beats a week of guessing.

## License

No license has been chosen yet. Until the project owners decide, the code
is **not** licensed for reuse. See
[docs/license-decision.md](docs/license-decision.md) for the options and
what the decision needs.
