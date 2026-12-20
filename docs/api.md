# API contract

REST API for the Annalakshmi mobile app and coordinator tools, served by
Django REST Framework.

- **Base URL:** `/api/v1/` (e.g. `http://localhost:8000/api/v1/` in dev)
- **OpenAPI schema:** `/api/schema/`
- **Docs UI:** `/api/docs/` (Swagger UI / ReDoc — confirm the exact path
  against the backend URL config; the schema is the source of truth)
- **Format:** JSON request/response bodies, UTF-8. Dates `YYYY-MM-DD`,
  datetimes ISO 8601 with timezone.

This document is the contract summary. The generated OpenAPI schema is
authoritative for field-level detail; if the two disagree, fix whichever
is wrong in the same PR.

## Authentication

Phone-number identity, WhatsApp OTP only. No passwords, no SMS fallback.

| Step | Call |
| --- | --- |
| 1. Request a code | `POST /api/v1/auth/otp/request` with `{"phone": "+14255550100"}` |
| 2. Verify the code | `POST /api/v1/auth/otp/verify` with `{"phone": "+14255550100", "code": "123456"}` → returns a DRF token |
| 3. Use the token | Header `Authorization: Token <token>` on every other request |
| 4. Who am I | `GET /api/v1/auth/me` → user, family, profile-completeness state |

Rules:

- Phone numbers are E.164 (`+` country code). Normalise on the server.
- Codes expire quickly (default 10 minutes), are single-use, and are
  attempt-limited. Requesting a new code invalidates the old one.
- Rate-limit OTP requests per phone and per IP; responses must not reveal
  whether a phone number is registered.
- In local dev (`WHATSAPP_PROVIDER=console`) the code is printed in backend
  logs. Console mode must be impossible to enable in production.
- Tokens are stored in secure device storage on mobile. Logging out
  deletes the token server-side (revocation endpoint) and on device.
- Roles: `volunteer`, `coordinator`, `admin`. Coordinator-only endpoints
  return `403` for volunteers; other families' private data returns
  `403`/`404` (prefer `404` where existence itself is sensitive, e.g.
  party host addresses).

## Conventions

- **Pagination:** list endpoints return
  `{"count": …, "next": …, "previous": …, "results": […]}` with
  `?page=` / `?page_size=` (capped). 
- **Filtering:** query parameters per endpoint, e.g.
  `GET /api/v1/awards?shelter=<id>`, `GET /api/v1/shifts?shelter=&from=&to=`.
- **Errors:** standard HTTP status codes with a JSON body:
  `{"detail": "Human-readable message"}` for single errors, or
  `{"field_name": ["error", …]}` for validation errors (DRF default).
  `400` validation, `401` unauthenticated, `403` forbidden, `404` not
  found, `409` state conflict (e.g. accepting an expired offer),
  `429` rate limited.
- **State transitions** are `POST` actions on the resource
  (`…/accept/`, `…/decline/`), never `PATCH` of a status field by
  clients. Invalid transitions return `409` with the current state.
- **IDs:** integer or UUID primary keys, consistent across the API;
  clients must treat them as opaque.
- **Privacy:** serializers are role- and relationship-aware. List
  payloads never contain host addresses, minors' details, dates of
  birth, or social IDs. See [privacy.md](privacy.md).

## Endpoints

> **Implemented vs planned:** the tables below describe the target contract.
> Implemented in the foundation backend today: OTP request/verify, `auth/me`,
> family create (`POST /families/`) + `families/me` + members + invite +
> member consents, shelters list/detail/create, shifts list/generate,
> offers/mine + accept/decline/choose-alternate/request-replacement,
> waitlist + waitlist/mine, parties list/create + join-requests +
> `join-requests/{id}/accept|decline`, menus list/create, delivery-runs/mine +
> `PATCH delivery-runs/{id}/status`, photos create, recognition list/generate,
> awards, imports create/preview/approve. The live OpenAPI schema at
> `/api/schema/` (Swagger UI at `/api/docs/`) is the source of truth.
> Rows such as logout, detail/PATCH endpoints, `join-requests/mine`,
> `awards/recompute`, import reject and the WhatsApp webhook are **planned**,
> not yet implemented.

### Auth & profile

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/auth/otp/request` | public | Send WhatsApp OTP to phone |
| POST | `/auth/otp/verify` | public | Exchange code for token; creates account on first login |
| GET | `/auth/me` | user | Current user + family + profile state |
| POST | `/auth/logout` | user | Revoke token *(planned; mobile sign-out clears the stored token today)* |

### Families & members

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/families/me` | user | Own family (create-on-first-access or 404 until registered) |
| POST | `/families/` | user | Register family (optional but recommended) |
| PATCH | `/families/me` | user | Update family name, preferred shelter, primary contact |
| POST | `/families/me/members/{id}/invite` | user | Invite adult member to verify own phone |
| POST | `/families/me/members/{id}/consents` | user | Set consent kinds: `birthday`, `social_tagging`, `photo`, `contact_sharing` (all default off) |
| POST | `/families/me/members` | user | Add member (name, relationship, phone, DOB, FB/IG/WhatsApp IDs — finish-later allowed) |
| PATCH | `/families/me/members/{id}` | user | Update member; adults verify their own phone |
| DELETE | `/families/me/members/{id}` | user | Remove member |

A volunteer can only ever access their own family through these
endpoints. Coordinator access to all families is via admin/coordinator
endpoints with audit logging.

### Shelters

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/shelters` | user | List active shelters (starting five + added ones) |
| GET | `/shelters/{id}` | user | Shelter detail (public fields only) |
| POST | `/shelters` | coordinator | Add a new shelter |
| PATCH | `/shelters/{id}` | coordinator | Update shelter, delivery instructions, active flag |

### Shifts & offers

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/shifts` | user | Shifts (filter `shelter`, `from`, `to`, `status`) |
| GET | `/shifts/{id}` | user | Shift detail |
| POST | `/shifts/generate` | coordinator | Generate Sunday shifts for a shelter/date range |
| GET | `/offers/mine` | user | Offers for my family (pending first) |
| GET | `/offers/{id}` | owner/coordinator | Offer detail incl. up to 3 alternates |
| POST | `/offers/{id}/accept` | owner | Accept — assigns shift, creates party + delivery run |
| POST | `/offers/{id}/decline` | owner | Decline (optional reason) |
| POST | `/offers/{id}/choose-alternate` | owner | Body `{"shift_id": <alternate_shift_id>}` — accept that date instead |

WhatsApp Yes/No/alternate replies will drive the same transitions via a
webhook *(planned; today WhatsApp is outbound notification and offers are
answered in the app)*. The API and WhatsApp must never diverge in state.

### Waitlist

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/waitlist/mine` | user | My family's waitlist entries |
| POST | `/waitlist` | user | Join waitlist (optional shelter preference) |
| DELETE | `/waitlist/{id}` | owner | Leave waitlist |
| GET | `/waitlist` | coordinator | Full waitlist for placement decisions |

### Cooking parties & join requests

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/parties` | user | Upcoming parties open to join requests (no addresses) |
| GET | `/parties/{id}` | user | Party card: date, shelter, menu, host first name, spots |
| PATCH | `/parties/{id}` | host/coordinator | Menu, capacity, notes |
| POST | `/parties/{id}/join-requests` | user | Request to join (counts as service on completion) |
| GET | `/parties/{id}/join-requests` | host/coordinator | Requests for my party |
| POST | `/join-requests/{id}/accept` | host | Accept — only now is the host address shared with the requester |
| POST | `/join-requests/{id}/decline` | host | Decline — no address shared |
| GET | `/join-requests/mine` | user | My family's requests and their states |

### Menus

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/menus` | user | Menu library |
| GET | `/menus/{id}` | user | Menu detail, items, shopping list |
| POST | `/menus` | coordinator | Add menu |
| PATCH | `/menus/{id}` | coordinator | Update menu |

### Delivery runs

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/delivery-runs/mine` | user | My family's upcoming/past runs |
| GET | `/delivery-runs/{id}` | assigned/coordinator | Run detail incl. shelter delivery instructions |
| PATCH | `/delivery-runs/{id}/status` | assigned | Body `{"status": "planned" \| "cooking" \| "en_route" \| "delivered" \| "confirmed" \| "cancelled"}` |

### Photos

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/photos` | user | Upload photo for a party/delivery run (multipart), with consent flag |
| GET | `/photos?party={id}` | user | Photos for a party (visibility-filtered) |
| DELETE | `/photos/{id}` | uploader/coordinator | Remove photo |

### Recognition & awards

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/recognition` | user | Recognition posts (published; drafts coordinator-only) |
| POST | `/recognition/generate` | coordinator | Generate draft post for a completed shift, with signup link |
| PATCH | `/recognition/{id}` | coordinator | Edit/approve/mark posted |
| GET | `/awards?shelter={id}` | public | `{shelter, window, awards:[{rank, family_id, family_name, services_last_12m, meals_served, last_served, tier}]}` rolling 12 months |
| POST | `/awards/recompute` | coordinator | Recompute award snapshot |

### Past-meals imports

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/imports` | coordinator | Upload past-meals file; creates batch |
| GET | `/imports/{id}` | coordinator | Batch summary |
| GET | `/imports/{id}/preview` | coordinator | Parsed rows with duplicate/conflict flags |
| POST | `/imports/{id}/approve` | coordinator | Approve selected rows → ServiceRecords |
| POST | `/imports/{id}/reject` | coordinator | Reject batch/rows |

### Webhooks (not client-facing)

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/webhooks/whatsapp` | Meta | Webhook verification handshake |
| POST | `/webhooks/whatsapp` | Meta | Inbound replies (Yes/No/alternate), delivery receipts; verify `X-Hub-Signature-256` with the app secret |

Exact webhook path is set in the Meta app config — keep code and
[whatsapp-setup.md](whatsapp-setup.md) in sync.

## Examples

Request an OTP (dev: read the code from backend logs):

```bash
curl -X POST http://localhost:8000/api/v1/auth/otp/request \
  -H 'Content-Type: application/json' \
  -d '{"phone": "+14255550100"}'

curl -X POST http://localhost:8000/api/v1/auth/otp/verify \
  -H 'Content-Type: application/json' \
  -d '{"phone": "+14255550100", "code": "123456"}'
# → {"token": "…", "user": {…}, "profile_complete": false}
```

Accept an offer:

```bash
curl -X POST http://localhost:8000/api/v1/offers/42/accept \
  -H 'Authorization: Token <token>'
# → 200 with the assigned shift, party, and delivery run
# → 409 if the offer already expired or was withdrawn
```

## Versioning & changes

- Breaking changes require a new version prefix (`/api/v2/`) or a
  coordinated app release; mobile apps in the wild update slowly.
- Additive fields are fine. Never rename/remove fields in `v1` without
  checking mobile usage.
- Update this doc and regenerate/check the OpenAPI schema in the same PR
  as any endpoint change.
