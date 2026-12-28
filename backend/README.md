# Annalakshmi backend (Sewa Seattle)

Django 5.1 + Django REST Framework + PostgreSQL (SQLite fallback for local
dev/tests). Sign-in is **mobile + WhatsApp OTP only** — no SMS, no volunteer
passwords. Branding: deep purple / maroon / gold / cream; Sewa Seattle and
Annalakshmi logos (uncropped copies) live in `apps/core/static/core/img/`.

## Run locally

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo        # 5 shelters + labelled demo families (555 numbers)
python manage.py runserver
```

- Coordinator web: http://localhost:8000/ (staff login via `/admin/login/`)
- API docs (OpenAPI): http://localhost:8000/api/docs/ · schema: `/api/schema/`
- Tests: `python manage.py test`
- Reminders (cron daily): `python manage.py send_reminders`

Demo coordinator: phone `+15550100001`. Request an OTP; in `DEBUG` the
response includes `dev_code` so local testing works without WhatsApp.
**`dev_code` is never returned when `DEBUG=false`.**

## Configuration (env)

See `.env.example`. Key vars: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`,
`DJANGO_ALLOWED_HOSTS`, `DATABASE_URL` (or `PGDATABASE/PGUSER/PGPASSWORD/
PGHOST/PGPORT`) for Postgres — unset means SQLite. WhatsApp:
`WHATSAPP_PROVIDER=console` (default, logs only) or `cloud` with
`WHATSAPP_ACCESS_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID` +
`WHATSAPP_OTP_TEMPLATE` (an approved Meta template). `PUBLIC_SIGNUP_URL`
is the link carried by recognition posts and invites.

Docker: `docker build -t annalakshmi-backend . && docker run -p 8000:8000
-e DJANGO_DEBUG=false -e DJANGO_SECRET_KEY=... annalakshmi-backend`
(runs migrations, then gunicorn).

## Layout

| App | Owns |
|---|---|
| `apps/core` | UUID/timestamp base model, permissions, branded coordinator web, `seed_demo` |
| `apps/accounts` | Phone user, OTP challenge + lifecycle service, auth API |
| `apps/families` | Family (scheduling unit), members, consent; privacy serializers |
| `apps/shelters` | Shelter, coordinator assignment; five starting shelters |
| `apps/shifts` | Sunday shifts, offers, waitlist, cooking parties, menus, delivery runs, service records, photos; fair-scheduling service |
| `apps/communications` | Notification log + WhatsApp provider interface (console / Cloud API) |
| `apps/recognition` | Recognition posts; award ranking (Platinum top 5, Gold next 10, Silver rest, rolling 12 months) |
| `apps/imports` | Past-meals import: match / dedupe / conflict preview, coordinator approval |

## API contract (`/api/v1/`, Token auth: `Authorization: Token <key>`)

```
POST auth/otp/request/ {phone}            -> {detail, phone, dev_code? (DEBUG only)}
POST auth/otp/verify/  {phone, code}      -> {token, user, is_new_user}
GET  auth/me/
POST families/                            register family (creator = primary member)
GET|PATCH families/me/
POST families/me/members/                 PATCH|DELETE families/me/members/{id}/
POST families/me/members/{id}/invite/     WhatsApp invite; adult verifies own phone
POST families/me/members/{id}/consents/   {birthday, social_tagging, photo, contact_sharing}
GET|POST shelters/                        POST = add-new-shelter (coordinator)
GET  shelters/{id}/
GET  shifts/?shelter=&from=&to=&status=
POST shifts/generate/                     coordinator; {shelter_id?, weeks?, offer_next?}
GET  offers/mine/
POST offers/{id}/accept/ | decline/ (returns 3 alternates) | choose-alternate/ {shift_id}
POST offers/{id}/request-replacement/
GET|POST waitlist/    GET waitlist/mine/
GET|POST parties/                         address hidden until host accepts
POST parties/{id}/join-requests/
POST join-requests/{id}/accept/ | decline/   accept shares address + counts as service
GET|POST menus/                           POST coordinator-only
GET  delivery-runs/mine/   PATCH delivery-runs/{id}/status/ {status, meals_delivered?}
POST photos/                              requires consent_confirmed=true
GET  recognition/      POST recognition/generate/   (coordinator)
GET  awards/?shelter={id}
POST imports/          CSV file or {rows:[...]} (coordinator)
GET  imports/{id}/preview/   POST imports/{id}/approve/
```

## Privacy rules enforced in serializers

- Other volunteers see only family name/member count — never DOB,
  social IDs, home address, or phone. Families carry no contact
  email or city/area (shelter city/area and program city remain).
- Cooking-party address: host family, accepted guests, coordinator only.
- DOB is finish-later; birthday wishes month/day only and social tagging
  only with explicit consent (default off). Minors: no login/invite, and
  consent flags cannot be switched on via the API.
- Shelter contact phone: coordinator only.

## Fair scheduling

`apps/shifts/services.rank_families` scores families (explainable reasons
returned): services in rolling 12 months vs the 2–3/year target, days since
last service, preferred shelter, 30-day decline
cooldown, already-booked penalty. Assign-time fairness carries
`prefers_this_shelter` and no distance/location signal. Waitlisted families are offered first.
Declining returns 3 alternate Sundays. Reminders go out 1 month and 1 week
before an accepted shift (`send_reminders`), with a replacement path.

## Known stubs / next steps

- WhatsApp Cloud provider sends template messages; inbound keyword
  replies (welcome opt-in choices, STOP) are handled by the signed
  webhook. Offer Yes/No replies need WhatsApp button payloads.
- Multi-program roles, non-user volunteers and opt-in guardrails are
  documented in `../docs/roles.md`.
- Photo upload stores files locally (`MEDIA_ROOT`); use S3/GCS in prod.
- No Celery: reminders are a management command for cron.

One-tap Meta connect for supervisors: see `../docs/meta-connect.md`.

Railway deployment guide: docs/railway-deployment.md
