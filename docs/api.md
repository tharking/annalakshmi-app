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

## Signup and family inputs

- Adding a member (`POST /families/me/members/`, organizer
  family-member endpoint, onboarding family group) requires an
  explicit Child under 18 answer: `is_minor_override` / `is_minor`
  as a JSON boolean. Adult phone is optional; omit contact fields
  for children, the server discards them for minors. Legacy cached
  clients that sent null/omitted with a phone are still treated as
  adult (children never carried a phone in those clients);
  unanswered with no phone returns 400.
- `POST /shifts/create/` accepts optional local `start_time`
  (`"09:30"`). Malformed IDs, invalid menu selections, and
  out-of-range numbers return 400 (meals_needed 1-1000, generate
  weeks 1-52, custom_serves 1-1000, list offset up to 100000).
  A date before today is also refused with 400.
  An unknown shelter UUID returns 404. Omit the shelter filter
  for authorized bulk generation; an empty shelter ID is invalid
  and never generates for every shelter.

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
  logs. Console mode must be impossible to enable in production. Staging
  shows/prefills the code only with `WHATSAPP_PROVIDER=console` set
  explicitly; an unresolved provider (e.g. `WHATSAPP_PROVIDER=program`
  with no program context on a normal sign-in, or console in
  beta/production) fails the send with `502 whatsapp_send_failed` and
  no code is issued — the API never claims "Code sent" when nothing
  was sent. Reminders likewise send only the nearest window: joining
  within 7 days gets the 1-week reminder only, 8-30 days out gets the
  1-month reminder.
- Tokens are stored in secure device storage on mobile. Logging out
  deletes the token server-side (revocation endpoint) and on device.
- Roles: `volunteer`, shelter `coordinator`, **Program Supervisor**
  (manages one program's shelters/volunteers/channels), global
  `admin`. Cross-program access returns `404` (another program's
  shelters, members, and channel config are invisible, not just
  forbidden); coordinator-only actions inside your program return
  `403` for volunteers.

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
> parties list/create + instant join-requests (host accept/decline
> removed, 410), menus list/create, delivery-runs/mine +
> `PATCH delivery-runs/{id}/status`, photos create, recognition list/generate,
> awards, imports create/preview/approve. The live OpenAPI schema at
> `/api/schema/` (Swagger UI at `/api/docs/`) is the source of truth.
> Rows such as logout, detail/PATCH endpoints, `join-requests/mine`,
> `awards/recompute` and import reject are **planned**,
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
| PATCH | `/families/me` | user | Update family name, primary contact (no main/preferred shelter; `mapped_shelter_ids`/`mapped_shelter_names` are read-only, `main_shelter_id`/`preferred_shelter` deprecated nulls) |
| POST | `/families/me/members/{id}/invite` | user | Invite adult member to verify own phone |
| POST | `/families/me/members/{id}/consents` | user | Set own privacy opt-outs: `hide_phone`, `hide_profile_picture`, `no_tagging`, `diagnostics_off` (all default off; old kinds ignored; own record only, 403 `privacy_own_only` otherwise) |
| GET | `/families/me/privacy-preview/` | user | 3-ring "Preview as…" for own family: promise, choices, and what Volunteers / Signup team & family / Organizers each see (same serializers as real payloads) |
| POST | `/families/me/members` | user | Add member (name, relationship, phone, child-under-18 flag) |
| PATCH | `/families/me/members/{id}` | user | Update member; adults verify their own phone |
| DELETE | `/families/me/members/{id}` | user | Remove member |
| GET | `/families/search/?q=` | user | Find an existing family by family/adult-member name (min 3 letters). Results: id, family name, adult first names, `already_requested` only — never phone/address or a child's name; a phone-like query matches nothing |
| POST | `/families/join-requests/` | user | Ask to join a family (`{family_id, relationship?, message?}`). One pending request per person; a family with another adult cannot be merged by one person asking (`409 established_family`). Adult members are notified on WhatsApp (Approve/Decline buttons) and in-app |
| GET | `/families/join-requests/mine/` | user | My join requests, newest first (status only, no approver phone) |
| GET | `/families/me/join-requests/` | adult member | Pending requests to join my family: requester name, adults/children joining, relationship, message — never the requester's phone or children's names |
| POST | `/families/join-requests/{id}/approve/` | adult member of target family | Approve: the requester's family record and history merge into this family (one number, one family); requester is notified on WhatsApp |
| POST | `/families/join-requests/{id}/decline/` | adult member of target family | Decline: nothing changes; the requester may ask again later |
| POST | `/families/join-requests/{id}/withdraw/` | requester | Withdraw a pending request |

A volunteer can only ever access their own family through these
endpoints. Coordinator access to all families is via admin/coordinator
endpoints with audit logging. Join-request approval also works from
the WhatsApp quick-reply buttons (`family_join:approve|decline`);
only an adult member of the target family, tapping from their own
number, can decide.


### Onboarding join-family (Dec 27 2026)

New-user order: mobile + WhatsApp OTP, first/last name, post-auth
confirmation of any link context (program / family / Signup), program
pick (auto-assigned when there is no context and a single active
program), then family setup. A number already in a family record signs
straight into that family and only confirms. Every mutating endpoint
returns the full onboarding state; incomplete onboarding reprompts on
every launch (`reprompt_on_launch`) and skipped steps stay resumable
(`resumable_steps`, `home_alert`) from Home/Profile.

State fields: `user{id,name,first_name,last_name,phone}`,
`needs_name`, `needs_program`, `needs_family_setup`,
`family_skipped`, `program_skipped`, `skipped_steps`,
`resumable_steps`, `is_complete`, `blocking`, `reprompt_on_launch`,
`home_alert`, `next_step`
(`name|confirm_context|program|family|family_join_pending|done`),
`source`, `family_mode`, `family{id,name,members[{first_name,
avatar_url,is_minor,is_you}],adult_members}` (own family),
`programs_joined[]`, `available_programs[]` (only while
`needs_program`), `program_auto_assign{available,program}`,
`confirmation` (null, or `{required,source,program,family,signup,
role,expires_at}`), `pending_join_request`,
`same_last_name_suggestions[]`. Program payload:
`{id,slug,name,brand_name,tagline,logo_url,city,region,is_default,
joined}`. Other-family payload (suggestions/search/confirmation):
`{id,name,adult_first_names,adult_members[{first_name,avatar_url}]}`
only — never phone, minors, or address.

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| GET | `/onboarding/state/` | user | Onboarding state (above). After OTP the server also matches live number-bound invites by `invited_phone_hash` (phase 1, no paste/token on device) and returns them as the confirmation card with `confirmation.matched_by: "number"` (`"link"` when a deep-link token set the context); nothing joins until `/onboarding/confirm/` |
| POST | `/onboarding/name/` | user | `{first_name,last_name}` |
| GET | `/onboarding/programs/` | user | All active programs for the picker |
| POST | `/onboarding/program/` | user | `{program_slug?}` pick; empty auto-assigns (link context or single program), else `400 program_required` with `available_programs`. Adds `joined_program`, `auto_assigned` |
| POST | `/onboarding/program/skip/` | user | No program skip: `409 program_required` (joining a program is required; only family setup may skip) |
| GET | `/onboarding/family-suggestions/` | user | Same-last-name families, privacy payload |
| GET | `/onboarding/family-search/?q=` | user | Alias of `/families/search/` |
| POST | `/families/join-requests/` | user | Ask to join a suggested/searched family; adult members notified on WhatsApp (`family_join_request` template) + in-app; one adult approves (may mark the requester under 18: `mark_minor` on approve); expires after 14 days (`410 request_expired` on a late decision) |
| POST | `/onboarding/family/` | user | Create family group `{last_name?\|family_name?,members?:[{name,phone?,relationship?,is_minor}],skip_members?}`; a member number already in another family is `409 prompt_join_existing` with privacy-safe `existing_family` and no partial write |
| POST | `/onboarding/family/skip/` | user | Skip family setup; default one-member family, resumable |
| POST | `/onboarding/context/` | user | Store link context `{program_slug?\|family_invite_token?\|signup_invite_token?,role?,source?}`; returns state with the confirmation card; nothing joins yet |
| POST | `/onboarding/confirm/` | user | `{role?}` join exactly what the card showed (program, family invite direct add, or Signup team); adds `confirmation_result` |
| POST | `/families/me/invites/` | adult member | Family invite link `{invited_name?,invited_phone?}`; 1-year single-use, raw token returned once (`token,url,deep_link,expires_at`); redeeming adds directly, no approval; bound by number hash when `invited_phone` is set -- that number sees the invite automatically after OTP sign-in even without opening the link; a different number (forwarded invite) ignores the invite and onboards as a fresh download |
| POST | `/programs/{slug}/onboarding-invites/` | organizer | Organizer invite link for a volunteer; redeeming joins the program, family setup follows |
| GET | `/onboarding/invites/{token}/` | public | Invite landing: kind, status, expiry, program, family privacy payload |

Adding a member whose number is in an established (multi-adult) family
is `409 prompt_join_existing` with `established_family: true`, even
with `confirm_merge`: established-family merges are organizer-only
(`POST /programs/{slug}/families/merge/`). On join approval, a
name-only member record with the requester's exact name and no number
is connected to the new number instead of duplicated.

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
| GET | `/shifts/months/` | user | Months (`YYYY-MM`, ascending) with a Signup card matching `program`, `needs`, `mine`, `when=upcoming|past`, `shelter`, `has_host`, `match=all\|any` filters; Signups pager arrows skip empty months (#79) |
| GET | `/shifts/{id}` | user | Shift detail |
| POST | `/shifts/generate` | coordinator | Generate signups for a shelter/date range |
| GET | `/offers/mine` | user | Offers for my family (pending first) |
| GET | `/offers/{id}` | owner/coordinator | Offer detail incl. up to 3 alternates |
| POST | `/offers/{id}/accept` | owner | Accept — assigns shift, creates delivery run |
| POST | `/offers/{id}/decline` | owner | Decline (optional reason) |
| POST | `/offers/{id}/choose-alternate` | owner | Body `{"shift_id": <alternate_shift_id>}` — accept that date instead |

WhatsApp Yes/No/alternate replies will drive the same transitions via a
webhook *(planned; today WhatsApp is outbound notification and offers are
answered in the app)*. The API and WhatsApp must never diverge in state.

### Waitlist (removed)

Removed Dec 24, 2026. Historical rows are kept; the old waitlist
endpoints return `410 waitlist_removed`. Pick an open signup or
join a hosted Signup as a contributor instead.

### Asks to serve (removed)

Removed Dec 28, 2026. Signing up for an open role and joining a
cooking party as a contributor confirm instantly; application
list/approve/reject/withdraw and host join accept/decline return
`410`. Legacy pending rows are resolved by the one-time
`cleanup_legacy_asks` management command (dry-run by default;
`--apply` auto-accepts the earliest waiting family per future
open role, closes others with a slot-filled notice, closes
past/filled rows quietly, and auto-accepts future party joins
within capacity/cap; idempotent).


### Cook-together (removed, folded into contributor)

Removed Dec 28, 2026. Joining a hosted Signup is instant
`POST /shifts/<id>/apply/` with `role: contributor` — instant
while the host plan keeps contributor joins open and under any
cap (Jan 1 2027), no host approval, no guest spots. Menu, supplies,
PayPal/Venmo/Zelle, pics, and the host address (Signup team +
organizers only) all live on the Signup. Legacy accepted guests
were converted to contributors by migration; pending asks closed.
Old endpoints: `GET /parties/` returns `[]` for older app builds;
party detail/create/join/accept/decline/withdraw return
`410 cook_together_removed`. The internal `CookingParty` mirror
row remains for grouped-Signup address/menu history only and is
not a user-facing entity.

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
| PATCH | `/delivery-runs/{id}/status` | assigned | Body `{"status": "planned" \| "cooking" \| "en_route" \| "delivered" \| "confirmed" \| "cancelled", "meals_delivered"?: int}`. `delivered` is refused before the Signup date (`delivery_before_date`); `meals_delivered` must be a positive whole number at most twice the planned total (grouped shelters summed), unless an organizer/coordinator confirms a larger delivery (`invalid_meals_delivered` / `meals_over_limit`). On a Signup that is already ready for post or completed, `delivered` keeps that stage |

### Photos

| Method | Path | Who | Purpose |
| --- | --- | --- | --- |
| POST | `/photos` | user | Upload photo for a Signup/delivery run (multipart), with consent flag |
| GET | `/photos?party={id}` | user | Photos for a Signup (visibility-filtered) |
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
| GET | `/api/v1/webhooks/whatsapp/` | Meta | Webhook verification handshake (`hub.verify_token`/`hub.challenge`; per-program token from channel config, else env) |
| POST | `/api/v1/webhooks/whatsapp/` | Meta | Inbound messages, `X-Hub-Signature-256` verified with the program's app secret (else env; refused outside DEBUG when no secret is configured). Keywords honoured immediately: YES stay, MANUAL auto-scheduling opt-out, LEAVE program opt-out, STOP program opt-out + suppression, START rejoin; delivery/read/failed statuses update trial-batch metrics. Offer Yes/No handling is a later milestone |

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


## Programs (multi-program)

Annalakshmi is one **Program**; other groups run their own programs
with their own shelters, volunteers, WhatsApp account, and
Facebook/Instagram pages on the same deployment. The program, not
the city, is the isolation boundary: one city can have several
programs (different supervisors/volunteers), fully isolated;
city/region are descriptive only, and signup links disambiguate by
program slug. A shelter belongs to
exactly one program; a family may join several programs; shifts,
offers, parties, awards, recognition, and service records inherit
their program through the shelter.

| Call | Who | Notes |
| --- | --- | --- |
| `GET /api/v1/programs/` | signed in | Programs you belong to/supervise (admin: all; anonymous: default only) |
| `POST /api/v1/programs/` | admin | Create a program (+ empty channel config) |
| `GET /api/v1/programs/mine/` | signed in | My programs with `my_role`, `roles[]`, `coordinator_shelter_ids[]`, plus two-level presentation `display_role`/`display_role_label` (Organizer vs Volunteer), `is_organizer`, `can_manage_setup`, `organizer_shelter_ids[]` (see [roles.md](roles.md)) |
| `GET /api/v1/programs/<slug>/` | member/supervisor/admin | `404` cross-program |
| `PATCH /api/v1/programs/<slug>/` | supervisor/admin | Branding/city/description; slug immutable |
| `GET /api/v1/programs/<slug>/signup/` | public | Branding + active shelters, no private data; powers signup links |
| `GET /api/v1/programs/signup-by-shelter/<shelter-slug>/` | public | Legacy shelter-only links → default program |
| `POST /api/v1/programs/<slug>/join/` | signed in (family) | Join program, optional `shelter_slug`; idempotent |
| `GET /api/v1/programs/<slug>/members/` | supervisor/admin, or coordinator of any shelter in the program (read-only) | Privacy-safe volunteer list: `family_id`/`family_name` (+ public `family`), `membership_status`, `shelter_mappings[]` (shelter id/name/slug, eligible/is_active/source, this program only), `mapped_shelter_ids`/`mapped_shelter_names`, `pending_invite_count` (live Signup invites, any source), `is_blocked`; `?q=` searches family/member name or actively mapped shelter name. **No phone/social/address** — a coordinator needing a phone uses their own shelter's `/shelters/<id>/volunteers/`. Plain volunteer of the program: `403`; other program: `404` |
| `POST /api/v1/programs/<slug>/members/` | supervisor/admin | Add existing family by `phone` or `family_id` (or create phone-only volunteer with `name`). WhatsApp opt-in: `whatsapp_opt_in_basis` or `attest_whatsapp_opt_in:true` records the supervisor attestation; no basis → `unknown`, no shift messages. |
| `GET/PATCH /api/v1/programs/<slug>/members/<family_id>/` | supervisor/admin | Privacy-safe volunteer view incl. `members[]` (name/relationship/phone/primary/minor) and `whatsapp_opt_in` {status, basis, source, recorded_by_phone, recorded_at, opted_out_at, intro_sent_at, strictness}; edit name/`is_demo` (organizer test-family flip, audit-logged, #245)/`nearby_shelter_id` (maps family to that shelter + direct 10-mile neighbors)/primary name+phone only (legacy `city`/`area`/`contact_email` in a PATCH are ignored); `primary_phone` may only correct a number with no login yet — changing a linked sign-in number is refused `400 use_phone_change` (nothing in the PATCH saves; the volunteer moves their own number via the verified phone-change flow), and a number that already has a login is `409 phone_taken_by_user` |
| `POST /api/v1/programs/<slug>/members/<family_id>/whatsapp-opt-in/` | supervisor/admin | `{status: attested\|confirmed\|opted_out, basis}` — basis mandatory, audit-logged; overriding an opt-out is `409 opted_out_cannot_override` (volunteer must START / confirm link / claim+consent) |
| `POST /api/v1/programs/<slug>/members/<family_id>/family-members/` | supervisor/admin | Add family member `{name, relationship, phone?, is_primary?, is_minor_override}`; one number one family (`409` clash, never silent merge), children under 18 carry no phone, no WhatsApp message sent |
| `PATCH/DELETE /api/v1/programs/<slug>/members/<family_id>/family-members/<member_id>/` | supervisor/admin | Edit/remove family member; primary contact and the family's last number are protected, a linked login member's phone cannot change here |
| `POST /api/v1/programs/<slug>/me/auto-scheduling/` | volunteer family | `{enabled, nearby_shelter_id?}` family turns own volunteer invitations on/off, no organizer approval; needs at least one mapped shelter, picking a nearby shelter in-flow when it has none (mapped to it + direct 10-mile neighbors); earliest open Signup across all mapped shelters offered; blocked families refused. Response: `mapped_shelter_ids`/`mapped_shelter_names`, `added_shelter_ids`/`added_shelter_names`; `main_shelter_id`/`main_shelter_name`/`main_shelter` deprecated nulls, and `main_shelter_id` in the request is a deprecated alias for `nearby_shelter_id` |
| `DELETE /api/v1/programs/<slug>/members/<family_id>/` | supervisor/admin | Soft-remove membership and cancel pending Signup invites; `?hard=true` hard-deletes only with no history, else `409` |
| `POST /api/v1/programs/<slug>/members/bulk-invitations/` | supervisor/admin | Bulk turn on volunteer invitations `{family_ids, attested:true}`; attestation mandatory (`400 attestation_required`), audit-logged per family; already-on/STOP/blocked/no-shelter/no-adult-contact families skipped with reasons, batch never fails on one family |
| `POST /api/v1/programs/<slug>/members/bulk-remove/` | supervisor/admin | Bulk soft-remove `{family_ids}` only; upcoming-Signup families skipped with reason, pending invites of removed families cancelled |
| `GET /api/v1/programs/<slug>/members/<family_id>/history/` | supervisor/admin | Past+future shifts, offers, service records, counts |
| `POST /api/v1/programs/<slug>/volunteers/import/preview/` | supervisor/admin | CSV `file` or JSON `{rows}`/`{csv}`; classify create/duplicate_review/error, writes nothing. Returns `suggested_whatsapp_opt_in_basis` to pre-fill for existing-volunteer uploads; rows carry `whatsapp_opt_in_status` preview |
| `POST /api/v1/programs/<slug>/volunteers/import/confirm/` | supervisor/admin | Create phone-only family/membership (+shelter mapping); duplicate phones are **queued for merge review**, never silently skipped/merged; created/queued/errors report. Attestation: per-row `whatsapp_opt_in_basis` column, or confirm-level `whatsapp_opt_in_basis` / `attest_whatsapp_opt_in:true` covering all rows (supervisor recorded as attester); no basis → opt-in `unknown`. `email`/`city`/`area`/`date_of_birth` columns, if present, are ignored (families carry no contact email or location) |
Volunteer cleanup is filters on the one Volunteers list (Dec 28
2026), not Setup screens: same phone twice, matched record check,
possible duplicates, no phone/name-only, welcome waiting/STOP,
marked cleanup, with decision/bulk actions in place. Home lines,
the Manage Volunteers badge and inbox/push alerts land on
Volunteers with the matching filter, like Signup alerts land on
Signups filtered. Setup keeps program settings, channels and
Import past meals only. The endpoints below are unchanged.

| `GET /api/v1/programs/<slug>/duplicate-reviews/?status=open\|all` | supervisor/admin | Merge-review queue for duplicate-phone uploads |
| `POST /api/v1/programs/<slug>/duplicate-reviews/<id>/resolve/` | supervisor/admin | `{action: merge_into_existing\|create_separate\|discard, note?}`; merge preserves memberships/history, deletes nothing; audit-logged |
| `GET /api/v1/programs/<slug>/whatsapp-send-batches/` | supervisor/admin | Staged welcome trial batches: status, cumulative metrics (sent/delivered/read/replies/stay/manual-only/program opt-outs/STOPs/blocks-reports/invalid), `chunks[]` (per-chunk metrics, `warning_active`, `warning_reasons[]` with code/chunk_number/count/threshold), batch `warning_reasons`, gate snapshot (`observation_window_hours`, `block_report_threshold_count`, `opt_out_threshold_count`, `invalid_threshold_count`, `opt_out_threshold_percent`), `last_chunk_sent_at`, `observation_unlock_at`, `observation_locked`/`continue_locked`, and `observation{window_hours,enabled,unlock_at,locked,override_by_phone,override_at,override_reason}`. Trial chunks select most recently active volunteers first (latest verified last-served in this program, then no-history, stable queue-order tie-break). Upload confirm returns the batch as `whatsapp_send_batch` |
| `POST /api/v1/programs/<slug>/whatsapp-send-batches/<id>/continue/` | supervisor/admin | Send next chunk after review; never auto-sends. Two gates, both audit-logged, either alone insufficient when both apply: (1) per-chunk warning (default any block/report, 2+ program opt-outs/STOPs, 3+ invalid, or opt-out/STOP rate > percent threshold, judged per chunk — cumulative never clears a bad chunk) requires `{confirm:true}`, else `409 warning_confirmation_required`; (2) observation window (default 24h after the last chunk, 0 disables) locks Continue until `observation_unlock_at`, else `409 observation_window_locked`; early override requires `{override_observation_window:true, override_reason:"…"}` (both, non-empty reason), else `409 observation_override_requires_acknowledgement_and_reason`. Error body carries `batch` with current locked/warning state |
| `POST /api/v1/programs/<slug>/whatsapp-send-batches/<id>/pause/` | supervisor/admin | Pause staged sending |
| `POST /api/v1/programs/<slug>/whatsapp-send-batches/<id>/cleanup/` | supervisor/admin | `{family_ids, action: remove\|mark, note?}` clean the list before resuming; remove inactivates membership + cancels queued welcomes |
| `GET /api/v1/programs/<slug>/claim-events/` | supervisor/admin | Volunteer records claimed via OTP, with name-mismatch / sensitive-history flags |
| `POST /api/v1/programs/<slug>/claim-events/<id>/action/` | supervisor/admin | `{action: flag\|revoke_link\|clear, note?}`; revoke unlinks the login pending review, history stays with the family |
| `GET /api/v1/programs/<slug>/roster/` | supervisor/admin | All shifts: shelter, date, cook family, delivery family, status; `?from=&to=&shelter=&status=` |
| `GET /api/v1/programs/<slug>/home-summary/` | any role in program | Role-first Home payload: volunteer next shift/history (incl. `last_signup_date`)/signups, needing-help only with no next Signup or pending action and host/delivery needs only (missing menu/outside_app never needs help), coordinator shelter queues + pending, supervisor totals (engaged volunteers, meals/services 12m + all time) + per-shelter status; sections only for roles held, cross-program 404 |
| `GET /api/v1/programs/<slug>/supervisors/` | supervisor/admin | List supervisors |
| `POST /api/v1/programs/<slug>/supervisors/` | admin only | Appoint supervisor by phone (multiple per program; no volunteer profile created) |
| `DELETE /api/v1/programs/<slug>/supervisors/<user_id>/` | admin only | Deactivate one supervisor; last active one cannot be removed (`409`) |
| `GET/PATCH /api/v1/programs/<slug>/channel-config/` | supervisor/admin | WhatsApp/FB/IG config incl. `whatsapp_opt_in_strictness` (`attestation_allowed` default \| `confirmation_required`), `whatsapp_trial_batch_size` (default 10), `whatsapp_trial_observation_hours` (default 24; 0 disables the post-chunk observation lock), per-chunk warning counts `whatsapp_trial_block_report_threshold_count` (default 1), `whatsapp_trial_opt_out_threshold_count` (default 2), `whatsapp_trial_invalid_threshold_count` (default 3; count 0 disables that trigger), legacy per-chunk `whatsapp_trial_opt_out_threshold_percent` (default 25, kept as an additional trigger), and `whatsapp_intro_template`. Gate edits apply to new batches (snapshotted at creation). Secrets write-only, responses show `<field>_configured` + `<field>_masked` (last 4) only |
| `POST /api/v1/programs/<slug>/channel-config/test-whatsapp/` | supervisor/admin | Test to supervisor's own phone only; dry-run simulates, no network |
| `POST /api/v1/programs/<slug>/channel-config/test-facebook/` / `test-instagram/` | supervisor/admin | Dry-run simulates; live requires `{confirm:true}` (public post), else `409 requires_confirmation` |

Signup links carry the program:
`{PUBLIC_SIGNUP_URL}/<program-slug>/<shelter-slug>` (defaults to
`{PUBLIC_BASE_URL}/signup/...`; set it to the web origin on
split-host deploys) and mobile
deep link `annalakshmi://signup/<program>/<shelter>`. Family
registration accepts `program_slug` and creates the membership;
picking a shelter joins its program. OTP requests accept
`program_slug` so codes send from that program's WhatsApp account
(returning-user login without it uses the env/default account).
List endpoints (`shelters`, `shifts`, `parties`, `recognition`,
`awards`) accept `?program=<slug>` and are always scoped to the
caller's programs.


## Meta connect (one-tap WhatsApp / Facebook / Instagram)

Supervisor-only flow for connecting a program's WhatsApp account
(Meta Embedded Signup) or Facebook Page + linked Instagram account
(Facebook Login for Business) from Channel Settings, instead of
pasting tokens by hand. Full guide: [meta-connect.md](meta-connect.md).
Manual channel-config entry above remains the advanced fallback.

| Call | Who | Notes |
| --- | --- | --- |
| `POST /api/v1/programs/<slug>/meta-connect/start/` | supervisor/admin | Body names the channel to connect (`whatsapp` or `facebook`). Creates a short-lived connect session and returns what the client needs to launch Meta's login flow (authorization URL / JS SDK parameters). If Meta connect is not configured on this deployment: `503` with code `meta_connect_not_configured`; clients show the manual-fallback note |
| `GET /api/v1/programs/<slug>/meta-connect/status/` | supervisor/admin | Per-channel connection state: connected or not, which WABA/number or Page/Instagram account is connected (IDs, display number/handle), and whether connect is configured on this deployment. **Tokens are never returned** — at most configured/masked indicators, as with channel-config secrets |
| `POST /api/v1/programs/<slug>/meta-connect/complete/` | supervisor/admin | Body carries the authorization `code` from Meta's JS SDK flow (plus the session/state it belongs to). Backend exchanges the code server-side; the resulting tokens are stored encrypted per program and never echoed back. Bad or mismatched state → error code `invalid_state` |
| `GET /api/v1/programs/<slug>/meta-connect/sessions/<id>/` | supervisor/admin | One connect session: state (pending / awaiting selection / completed / expired / failed) and, when Meta returned several assets, the selectable WABAs/numbers or Pages/Instagram accounts (IDs and display names only, no tokens). Expired session → error code `session_expired`; start again |
| `POST /api/v1/programs/<slug>/meta-connect/sessions/<id>/select/` | supervisor/admin | Body identifies the chosen asset (WABA + phone number, or Page + optional linked Instagram account) from the session's options. Finalises the connection for that channel. Selecting an asset not offered by the session is rejected; expired session → `session_expired` |
| `POST /api/v1/programs/<slug>/meta-connect/disconnect/` | supervisor/admin | Body names the channel. Removes the stored connection (tokens + IDs) for that program/channel. Does not delete anything in Meta, and does not change recorded opt-ins/opt-outs |
| `GET /api/v1/meta/connect/callback/` | public (Meta redirect) | OAuth redirect target registered in the Meta console (`META_CONNECT_REDIRECT_URI`). Validates `state` (`invalid_state` on mismatch), completes the server-side exchange, then redirects back into the app (`META_CONNECT_APP_RETURN_URL`, default `annalakshmi://meta-connect`). Carries no program data beyond the opaque state |

Rules:

- **Supervisor-only:** every `programs/<slug>/meta-connect/…` call
  requires supervisor (or admin) of that program; other programs
  return `404`, non-supervisors in the program `403`, as elsewhere.
  Only the callback is public, and it is authorised by its opaque,
  single-use `state`, not by a login token.
- **Tokens never returned:** no response in this section (or anywhere)
  contains an access token. Tokens live encrypted in the database
  (`PROGRAM_SECRETS_ENCRYPTION_KEY`), like manually pasted ones.
- **Connecting enables nothing:** a completed connection leaves the
  channel off and posting in dry-run; enabling/live remain separate
  channel-config changes under the existing triple safety.
- **Error codes:** `meta_connect_not_configured` (`503`, operator
  has not set the `META_*` connect env vars — see
  [configuration.md](configuration.md)), `invalid_state` (state
  mismatch/replay on complete or callback), `session_expired`
  (login/selection session timed out; nothing half-saved, start
  again). Errors use the standard body shape plus a `code` field.
- Connect/disconnect/select are audit-logged (who, when, which
  channel/asset — never token values).

## Role endpoints (supervisor / coordinator / volunteer)

See [roles.md](roles.md) for the full model (program-first, user ≠
volunteer, capability matrix, documented behaviors).

| Call | Who | Notes |
| --- | --- | --- |
| `GET /auth/me/` | signed in | `family_id` may be null; `is_organizer`, `program_roles[]` (incl. `display_role`/`display_role_label`/`can_manage_setup`/`organizer_shelter_ids[]`), `volunteer_program_slugs`, `supervised_program_slugs`; `programs[]` entries also carry populated `my_role`, `roles[]`, `coordinator_shelter_ids[]` and the display fields (same as `programs/mine/`) |
| `POST /shelters/` , `PATCH /shelters/<id>/` | supervisor/admin | Adding/editing shelters is a supervisor duty. Create, coordinate edit, and reopen auto-attach families actively serving shelters within 10 miles (sticky leaves respected) and return `nearby_families_added` + `nearby_families_added_names`; missing coordinates attach nobody and set `coordinates_missing: true` (organizer flag: add coordinates to auto-map nearby families) |
| `GET/POST /shelters/<id>/coordinators/` | coordinator/supervisor list; supervisor/admin add | Multiple per shelter, by phone; creates login only, no volunteer profile |
| `DELETE /shelters/<id>/coordinators/<user_id>/` | supervisor/admin | Deactivate one coordinator |
| `GET/POST /shelters/<id>/volunteers/` | coordinator of shelter / supervisor | Shelter-volunteer mapping (eligible/notes); program members only. POST maps the family to this shelter plus direct 10-mile neighbors (sticky leaves respected; explicit `eligible:false` restricts this shelter only and does not expand) and returns `mapped_shelter_ids`/`mapped_shelter_names` + `added_shelter_*` |
| `PATCH/DELETE /shelters/<id>/volunteers/<family_id>/` | coordinator/supervisor | Per-shelter edit; delete soft-deactivates (sticky: auto-mapping never resurrects it) |
| `POST /shelters/<id>/join/` , `/leave/` | volunteer member | Self-service nearby-shelter pick/leave. Join maps the family to this shelter plus every active shelter within a direct 10-mile radius (not transitive; distance only, no city fallback) and returns `mapped_shelter_ids`/`mapped_shelter_names`, `added_shelter_*`, `coordinates_missing`. Leave is per-shelter and sticky; offers continue for remaining mapped shelters |
| `GET/POST /shelters/<id>/menus/` | member read; coordinator/supervisor add | Shelter menu selection from global library (`serves_override`, order, notes) |
| `PATCH/DELETE /shelters/<id>/menus/<selection_id>/` | coordinator/supervisor | Edit/deactivate selection |
| `POST /shifts/create/` | coordinator/supervisor | Single shift; no auto-default menu (host decides `menu_mode`); duplicate shelter/date `409`; a cancelled upcoming date at an open shelter reopens with no team |
| `GET /shifts/<id>/` | program member | Cook/delivery families; no pending-application count. List + detail also carry `contributors` (adult host/delivery/contributor people with avatar URLs, minors never included, capped at 12) + `contributor_count`, and `photo_thumbnails` (up to 4 **consented** photo URLs, empty when none consented), `pending_invite_count` (Ring 1 count only, never who), and `host_attendees` (Ring 2 team/organizers only, `""` for browsing volunteers) for the Signups card people/photo strip |
| `DELETE /shifts/<id>/` | coordinator/supervisor | Confirmed assignments → `409` unless `?force=true` (cancels + notifies) |
| `POST /shifts/<id>/assign/` `{family_id, role: cook\|delivery\|cook_delivery}` | coordinator/supervisor | Reassigns slot; syncs offer/run/party; family must be program member |
| `POST /shifts/<id>/unassign/` `{role}` | coordinator/supervisor | Frees slot(s) |
| `POST /shifts/<id>/unlink/` `{note?}` | host family or organizer (coordinator of removed/primary/promoted shelter, supervisor, admin) | Removes one shelter from a grouped Signup (host cannot cook that much): a linked shelter, or the primary itself — then the first linked Signup is promoted to primary and inherits party/delivery run/menu/pics/host details, remaining linked shelters unchanged. Removed Signup returns to Needs a family with host offer cancelled, organizers notified (host too when an organizer removed), party total + delivery/service records adjusted; returns `was_primary`, `promoted_shift_id`/`promoted_shelter_name`, `meals_removed`, `previous_total_meals`, `new_total_meals`, new primary `shift` + `unlinked_shift`. Solo or already-delivered Signups `409`, other families `403`, other program `404` |
| `POST /shifts/<id>/apply/` `{role, message?}` | volunteer member | Instant confirmation for open role: `cook` (host), `contributor` (instant while host plan open/under cap), `delivery`, `cook_delivery` (host+delivery). First team join clubs shelters within 10 miles. Blocked family 403, filled host/delivery 409 |
| Home summary / attention / queues | organizer/volunteer | No `applications_pending`, `pending_applications`, or `party_join_pending` counts anywhere; `future_signups` carries open Signups only (no pending applications) |
| `GET /shifts/<id>/invites/` | coordinator/supervisor | Invite dashboard: every invited family + status (pending/accepted+role/declined/cancelled/expired), stale-first suggestions excluding terminal/blocked/ineligible/same-date/team and test families (`is_demo` or only fictional 555 numbers), pending count vs target 3, `next_auto_candidates` (next 3 auto-eligible stale-first families auto-scheduling would invite while host or delivery is open; `open_role_intent` any/host/delivery + `auto_invite_role`), `invite_history` chronological timeline (date, family, source Auto/Organizer/Link/Signed up, invited role, reminders, outcome+date, auto-cancel event last; retained on cancelled Signups) |
| Daily cron `run_auto_scheduling` | system | Auto-cancel past unfilled Signups at date+7 (grace week; reason `no_host_found`/`no_delivery_found`, pending invites expire silently, party/run cancel, no credit, one batched organizer summary; recorded service/pics/delivery/credit/waiting/ready/completed never auto-cancels, flagged instead), then expire/remind/top-up to 3 pending while host or delivery is open (Any / Host-intent / Delivery-intent). Shift payloads carry `cancel_reason(_label)`, `cancelled_at`, organizer-only `past_unfilled` grace label, `open_role_intent`; family detail `invites.history` is organizer/own-family only |
| `POST /shifts/<id>/invites/` `{family_ids[], role?, override_terminal?}` | coordinator/supervisor | Invite multiple families at once (source=organizer, role = intended role); beyond 3 pending allowed with `warning`; ineligible families returned in `skipped` with reasons; `override_terminal:true` only for explicit organizer lookup/add re-inviting a declined/expired family (auto/suggestions never override) |
| `POST /shifts/<id>/invites/remind/` | coordinator/supervisor | Reminder to every pending invite for the Signup; families invited/reminded today are skipped (`reminded_count`, `reminder_skipped_count`) |
| `GET /shifts/<id>/invite-links/` | coordinator/supervisor | Phase 4 generic share links for the Signup: status (active/expired/revoked/exhausted), uses/max, redemptions audit. Never carries a token |
| `POST /shifts/<id>/invite-links/` `{role_intent?, label?, max_uses?}` | coordinator/supervisor | Create share link (defaults: any open role, expires 7 days or Signup date end, max 10 uses). Returns one-time `token`/`url`/`deep_link` for the share sheet; only the hash is stored |
| `POST /shifts/<id>/invite-links/share/` | coordinator/supervisor | One-tap shared link: create-or-reuse the primary Signup's single shared link (any role, auto label, expires 365 days from creation, unlimited uses, `max_uses`/`remaining_uses` null). No input. Returns the link row plus `token`/`url`/`deep_link` and `reused` (201 created, 200 reused with the same URL); after revoke/expiry the next tap mints a fresh link. Linked shelter resolves to the primary |
| `POST /invite-links/<id>/revoke/` , `POST /invite-links/<id>/rotate/` | coordinator/supervisor | Revoke, or rotate to a fresh token (old token dies immediately; rotate returns the new one-time token/URLs) |
| `GET /invite-links/<token>/` | public, no login | Landing: date, shelters + meals, total meals, open roles, host family name, role intent, link status. Never address/phone/payment handles. Unknown token 404 |
| `POST /invite-links/<token>/redeem/` `{role?}` | signed-in family | Accept host/contributor/delivery into the team via instant confirmation (`source=link`); a non-member family joins the program on redeem. Blocked 403, filled 409 `role_filled` + contributor/alternate options (no waitlist), expired/revoked/exhausted 410 |
| `POST /offers/<id>/accept/` `{role?}` | invited family | Accept invite picking host/contributor/delivery/host+delivery; first host wins (Signup row locked, slot re-checked), others may still take contributor/delivery. Past Signup refused (`signup_passed`), filled role refused (`role_filled`) on app and WhatsApp alike; WhatsApp replies say which |
| `POST /offers/<id>/decline/` `{skip?}` | invited family | Skip/decline is terminal for that Signup (never re-invited), returns alternate dates |
| `POST /offers/<id>/choose-alternate/` `{shift_id, role?}` | invited family | Instant signup on alternate date; original invite closes `alternate_taken` |
| `GET /shifts/<id>/applications/` , `GET /applications/mine/` | signed in | Removed (410 `asks_removed`): no asks to serve; `POST /shifts/<id>/apply/` instant-confirms |
| `POST /applications/<id>/approve/` / `reject/` / `withdraw/` | signed in | Removed (410 `asks_removed`): signing up confirms instantly, nobody approves an ask |
| `POST /offers/<id>/request-replacement/` | assigned family | Opens replacement; original stays assigned until confirmed |
| `GET /replacements/?program=&status=open` | program member | Open swap candidates in my programs |
| `POST /replacements/<id>/claim/` | volunteer member | First claim wins |
| `POST /replacements/<id>/confirm/` / `decline-claim/` / `cancel/` | original family or coordinator/supervisor | Confirm moves assignment |
| `POST /shifts/<id>/menu/` `{menu_text}` | host family or organizer | Simplify (Jan 1 2027): one text box menu, anytime except a cancelled Signup; empty clears (host arranging outside the app); 2000 chars max; send it on its own. Legacy `{menu_mode}` / `{menu_item_ids[]}` catalog payloads keep their old gates until the mobile catalog UI is deleted |
| `POST /shifts/<id>/supplies/` `{lines[]}` or `{key, checked}` | host family or organizer | Supply lines editable anytime except a cancelled Signup (before/on/after service day); checkoff persists on the primary |
| `POST /shifts/<id>/supplies/claims/` `{line_key, quantity}` | Signup team or organizer | Claim part/all of a supplies line, first-come, partial quantities allowed; non-team 403 + `contribute_cta` (no payment handles) |
| `POST /shifts/<id>/supplies/claims/<claim_id>/` `{action: release\|brought\|claimed}` | claiming family, host, or organizer | Release frees the claim; brought marks it done |
| Shift payload | program member | `menu_text` (Ring 1; `menu_names` returns `[menu_text]` when set), `row_status` per area (`people`/`shelters`/`menu_supplies`/`cooking`/`delivery`/`pics`/`wrap_up`: `ok`/`attention`/`blocking`/`not_yet` + summary; only host+shelter required, unset optional assumed ok, pics never block), `menu_mode`, `supply_claims` (first-come), `is_team_member`; `payment_handles` (host Zelle/Venmo/PayPal) for Signup team + organizers only, else null + `contribute_cta` to join as contributor to claim supplies or pay. Handles never in share cards, WhatsApp, captions, or public payloads |
| `GET/PATCH/POST /shifts/<id>/post/` | coordinator/supervisor | Thank-you post editor (grouped resolves to primary). GET: effective `caption` (organizer-edited wins; `?family_name=` previews the placeholder fix in `auto_caption` only, never clobbering an edit), `auto_caption`, `caption_is_edited`, `caption_edited_by/at`, `details_changed` (host details moved since the edit), `needs_family_name`, photo objects `photos[]` (`id,url,consent_confirmed,can_delete,selected,sort_order`; selected first in post order, non-consented always unselected), `photo_urls` (selected + consented only, post order). PATCH `{caption?, reset_caption?, selected_photo_ids?, family_name?}`: store edited caption (edited_by/at) and/or the full selected set in post order (empty = no pics; deselect keeps the pic on the Signup/Feed); `caption:null`/`reset_caption:true` returns to auto. Selected pics must belong to the Signup with consent confirmed, else `400` and nothing saves; `409` once completed/cancelled or before waiting-for-pics. POST confirms posted (Ready → Completed), rechecks consent of selected pics, and freezes the final caption (edited or auto) on the Signup. `GET /shifts/queue/` and home-summary ready/waiting items carry the same caption fields + photo objects + `photo_urls` |
| `POST /photos/` (multipart) , `GET /photos/?shift=&delivery_run=` | member/coordinator | Consent required; program-scoped list |
| `GET /recognition/queue/?shelter=&status=` | coordinator (own shelter) / supervisor | Approval queue |
| `PATCH /recognition/<id>/` | coordinator/supervisor | Edit draft (rejected → back to draft) |
| `POST /recognition/<id>/approve/` / `reject/` `{reason?}` | coordinator/supervisor | Sets approved_by/at or rejection reason |
| `POST /recognition/<id>/publish/` | coordinator/supervisor | Approved posts only (`409` otherwise); triple-safety provider results |

| `GET /party/<token>/` | public (bearer link) | Invite card page, program-branded; `?download=1` saves it; JSON with `Accept: application/json` |
| `POST /party/<token>/photos/` | public (bearer link) | Multipart photo upload, consent checkbox required |
| `POST /party/<token>/join-requests/<id>/accept/` / `decline/` | public (bearer link) | Removed (410): host approval no longer exists; wrong-party/expired/revoked/tampered → generic `404` |
| `GET/POST /parties/<id>/action-links/` | host/coordinator/supervisor | List link metadata / mint fresh link (URL once) |
| `POST /action-links/<id>/revoke/` | host/coordinator/supervisor | Revoke a link immediately |
| `POST /simulation-links/` | coordinator (own shelter) / supervisor, **staging/local only** | Mint a WhatsApp simulation link `{kind, family_id?, shift_id?, offer_id?, replacement_id?, party_id?, member_id?, join_request_id?, program_slug?, expires_in_hours?}`; URL returned once, only its hash stored |
| `GET /simulation-links/?program=<slug>` | coordinator/supervisor in scope, staging/local only | Recent simulation link metadata (never URLs/tokens) |
| `POST /simulation-links/<id>/revoke/` | coordinator/supervisor in scope | Revoke immediately (works even in production, so a link can always be killed) |
| `GET/POST /simulate/<token>/` | public (bearer token), **staging/local only** | Clearly-labelled staging simulation page for one WhatsApp message/reply; generic `404` when invalid/expired/revoked or in production |

WhatsApp simulation links (staging only, while Meta templates are in
review and the provider is the console): an organizer mints a link per
journey — `offer` (accept/decline/alternates), `reminder`
(confirm/substitute), `replacement` (cover/decline), `welcome`
(YES/MANUAL/LEAVE/STOP/START via `handle_inbound_keyword`),
`family_invite` (confirm), `party_decision` (host decides / guest
views), `upload_pics`, `otp` (staging code shown on the page only).
They reuse the hashed `VolunteerActionToken` row (`kind` set), expire
(default 72h, max 14d), are revocable and rate-limited, and both
creation and use refuse unless `APP_ENVIRONMENT` is `staging` or
`local`, and downstream sends are forced to the console provider so
a simulated reply never messages a real volunteer — in production a simulation link is a generic `404`. The
mobile entry is Manage/Setup → "WhatsApp simulation links" (hidden in
production builds).

Phone-only volunteers: CSV upload and `POST /programs/<slug>/members/`
with `{phone, name}` create family+member with **no login account**;
offer/confirmation/reminder WhatsApp messages to them carry the action
link, preceded once by a program introduction (why + STOP). Messages
are opt-in-checked: opted-out and unknown never receive shift
messages (blocked attempts logged `status=blocked`); minors are
routed to the adult primary contact. Later OTP signup with the same
phone claims the record (see guardrails in [roles.md](roles.md)).

## Self-service after claiming (phone-only → user)

Claiming never breaks assignments, party hosting, or history, and the
non-user path stays fully functional with zero account creation.
`POST /auth/otp/verify/` accepts optional `program_slug` /
`shelter_slug` (signup link), `name` (compared with the claimed
record's name for the supervisor claim review), and
`whatsapp_opt_in_consent` (explicit consent that re-opts-in after an
earlier STOP; without it an opt-out stands through claiming): a claimed or existing family also joins
that program (same family, other programs' history preserved). The
response adds `claimed_volunteer_record`, `claim_conflict`,
`family_id`, and `joined_program_slug`. Posting `POST /families/`
with `program_slug` when a family already exists likewise joins that
program and returns the existing family (`200`), never a duplicate.
Joining other shelters/programs afterwards:
`POST /programs/<slug>/join/` then `POST /shelters/<id>/join/`.
Family profile: `PATCH /families/me/` (legacy `city`/`area`/
`contact_email` fields from old clients are ignored on family and
organizer PATCHes, never stored or echoed back; families and
cooking parties carry no city/area and no contact email — shelter
city/area and program city are unaffected); member FB/IG IDs:
`PATCH /families/me/members/<id>/`; consents:
`POST /families/me/members/<id>/consents/`. A linked member's phone
cannot be edited directly (`400 use_phone_change`); member phones
that collide with another login/volunteer family are `409`.

| Call | Who | Notes |
| --- | --- | --- |
| `GET /me/shelter-mappings/?program=<slug>` | signed in | Caller's family shelter join/mapping state across every actively-joined program: one row per mapping (`shelter_id/name/slug/city/area`, `program_id/slug/name`, `joined`/`is_active`, `eligible`, `source` (`preferred`/`is_main_shelter` deprecated, always false); left shelters included with `joined:false`). No family (supervisor/coordinator-only) → `[]`. Optional `?program=` filter |
| `GET /me/history/?program=<slug>` | signed in | Own past/future shifts, offers, service records, award standing + counts, grouped per program (all programs the family belongs to; empty for supervisor/coordinator-only users). History rows (here, family/shelter detail, organizer volunteer history) carry server-decided `next_action` (`complete_signup` host/organizer waiting, `review_thank_you` organizer Ready, else null) plus `completion_label`/`cancellation_label`/`thank_you_no_pics`/`consented_photo_count`; attribution labels are withheld on another family's public history and non-team shelter past service |
| `POST /me/phone-change/request/` `{new_phone, program_slug?}` | signed in | WhatsApp OTP to the **new** number (console in dev; `dev_code` only when DEBUG). Program resolution: explicit slug, else first volunteer membership, else supervised program, else env/default account. Rate-limited (per number + per account), expiry/attempts as login OTP |
| `POST /me/phone-change/verify/` `{code, program_slug?}` | signed in | Switches login + linked/primary member phone atomically; keeps family/memberships/assignments/history; revokes outstanding action links; audit log + WhatsApp notice to both numbers; old number no longer signs in to the account. Returns `old_phone`, `phone`, `revoked_action_links`, `user` |
| `GET /programs/<slug>/claim-conflicts/?status=open\|all` | supervisor/admin | OTP signups that could not safely claim a record in this program (see below) |
| `POST /programs/<slug>/claim-conflicts/<id>/resolve/` `{status: resolved\|dismissed, note?}` | supervisor/admin | Marks the flag handled after manual resolution; never links/merges itself |

Phone change rejects with `409` and a clear `code`
(`phone_taken_by_user` / `phone_taken_by_volunteer`) if the new
number belongs to another account or to a claimed/unclaimed
volunteer record — checked at request and again at verify, so a
number taken in between fails without burning the code. No silent
merge, ever. Wrong/expired/attempt-limited codes return
`incorrect_code` / `code_expired` / `too_many_attempts` (`429`).

Claim conflicts: if the signup phone matches record(s) already
claimed by a different login, several records share the phone
(ambiguous — none auto-claimed), or the user already belongs to
another family, nothing is merged. The user proceeds as their own
account without that history (`claim_conflict: true` in the verify
response, no other family's details exposed), and a
`VolunteerClaimConflict` is flagged to the supervisors of the
involved families' programs (and global admin) via the
claim-conflicts endpoints above. Repeat sign-ins refresh the one
open conflict instead of spamming new ones.


## Release tracks and profile picture

- `GET /api/v1/app-config/` — public; release track
  (alpha/beta/production), beta invite-only flag,
  min/latest app version, maintenance message, feature flags.
  See [release-tracks.md](release-tracks.md).
- Beta sign-in: on `APP_ENVIRONMENT=beta`, OTP request/verify
  for a number not on the beta allowlist returns
  `403 {code: "beta_not_invited"}` before any code is sent.
  Organizers manage the list via access-settings actions
  `beta_add` / `beta_remove`.
- `POST /api/v1/me/profile-picture/` (multipart `picture`,
  JPEG/PNG/WebP, max 5 MB) and `DELETE` same path: own optional
  profile picture (in-app bubble for signed-in volunteers;
  see privacy.md). Minors: `403`.


## Telemetry Phase A (diagnostics, usage, organizer dashboard)

- `POST /api/v1/telemetry/errors/` (signed in) — one JS crash
  report `{error_type, message?, stack?, screen?, app_version?,
  build_number?, ota_update_id?, platform?, os_version?}`. Stored
  scrubbed (`log_scrub`) with a server-computed hashed family id;
  phone-shaped structured fields rejected `400`; rate-limited per
  family (`TELEMETRY_ERROR_RATE_LIMIT_PER_HOUR`, default 60).
  Diagnostics opt-out: `202 {accepted: 0, opted_out: true}`, nothing
  stored. Success: `202 {accepted: 1}`.
- `POST /api/v1/telemetry/events/` (signed in) — batch
  `{events: [{event, screen?, properties?, occurred_at?}], app_version?,
  build_number?, ota_update_id?, platform?}`, max 100. Event names
  and property keys (`screen|endpoint|status|source|role`) are
  allowlists; non-allowlisted events/properties are rejected/dropped
  and counted. Returns `202 {accepted, rejected}` (plus
  `opted_out: true` when diagnostics are off). Rate limit default
  600/hour/family (`TELEMETRY_EVENT_RATE_LIMIT_PER_HOUR`).
- `GET /api/v1/organizer/health-usage/?days=7|30&shelter_id=<uuid>`
  (organizer/coordinator only) — aggregates only: crash-free %,
  JS error count, API p50/p95 + 5xx rate (from aggregated
  `RequestStat` route-pattern rows), invite funnel by source with
  accept rate and median time to accept, Signup host/contributor/
  delivery fill by shelter, alternate-date and generic-link
  conversion, WhatsApp sent/failed by template, OTP
  requested/verified rate, active families per week, build/OTA
  distribution, stale-version families, top JS errors. Cron
  last-run is reported as `not_tracked` until job-run recording
  exists; `/healthz/` stays the live health probe.
- Retention: `python manage.py cleanup_telemetry` deletes
  telemetry older than 90 days; run daily from cron.

## Sewa Feed (program activity)

All program activity as privacy-safe cards, newest activity first.
Access: signed in **and** an actual role in the named program
(volunteer membership, shelter coordinator, program supervisor, or
global admin). There is no default-program fallback: no role,
another program, or an unknown slug are all `404`. Blocked
numbers/families can read but every write is `403`
(`code: number_blocked`).

| Call | Who | Notes |
| --- | --- | --- |
| `GET /programs/<slug>/feed/?cursor=&page_size=&shift=` | program role | `{results, next_cursor}`; keyset cursor on `last_activity_at`/`id`, `page_size` default 20, max 50. `shift=<id>` scopes to one Signup (linked id resolves to primary; unknown/other-program = empty). First fetch lazily backfills recent safe activity (capped, idempotent) when the program has no cards yet |
| `GET /programs/<slug>/feed/<id>/` | program role | One card |
| `DELETE /programs/<slug>/feed/<id>/` | organizer, Signup host, or person/family in activity; not blocked | `204`, soft delete for everyone; idempotent |
| `PUT` / `DELETE /programs/<slug>/feed/<id>/heart/` | program role, not blocked | Idempotent; returns the updated card |
| `GET /programs/<slug>/feed/<id>/hearts/?cursor=` | program role | `{results: [{name, family_name, avatar_url}], next_cursor}` |
| `GET /programs/<slug>/feed/<id>/comments/?cursor=` | program role | `{results, next_cursor}`, oldest first |
| `POST /programs/<slug>/feed/<id>/comments/` `{body}` | program role, not blocked | `201` comment; max 1000 chars; phone numbers, emails and links are refused `400` |
| `DELETE /programs/<slug>/feed/<id>/comments/<comment_id>/` | author or organizer | `204`, soft delete |
| `POST /programs/<slug>/feed/<id>/hide/` | organizer | Hides the card for everyone; idempotent |

Card: `{id, kind, headline, detail, created_at, last_activity_at,
actor: {family_name, avatar_url}, signup: {shift_id, date,
shelter_name, linked_shelter_names, total_meals} | null,
photos: [{id, url}], heart_count, hearted_by_me,
hearts_preview: [{name, family_name, avatar_url}], comment_count,
comments_preview: [comment], can_heart, can_comment, can_hide,
can_delete}`.
Comment: `{id, body, created_at, author: {name, family_name,
avatar_url, is_organizer}, can_delete}`. Names are family display
names only. Signup creation itself never creates a card, live or
in backfill. Kinds: `host_joined`, `contributor_joined`,
`delivery_joined`, `slot_reopened` (neutral, never
names the family that left), `shelter_linked`, `shelter_unlinked`,
`menu_set`, `menu_updated`, `supplies_opened`,
`contributions_opened` (host + payment handles on file; handles
never appear), `supply_claimed` / `supply_contributed` (coalesced),
`photos_uploaded` (coalesced, consented only, consent rechecked on
read), `delivered`, `thank_you_ready`, `thank_you_posted` (the
posted/completed transition). Emission is best-effort inside a
savepoint and suppressed for simulation links and seed/demo runs.

### Record a Signup manually

`POST /programs/<slug>/signups/manual/` — organizer only
(coordinator of each picked shelter, program supervisor, or
global admin; plain volunteer `403`, no program role `404`).
Body: `{date, shelters: [{id, meals_needed}], host_family_id?,
delivery_family_id?, contributor_family_ids?, new_host_family?,
new_delivery_family?, new_contributor_families?, menu_text?,
note?, notify?, photo_ids?}`. Inline new families are
`{name, phone?}` and need setup access; a phone that already
belongs to a family reuses that family. Test families are
refused unless the organizer's Profile debug is ON. Existing
same-day shelter Signups are reused/grouped, never duplicated;
a different existing host/delivery is `409`. Past + host +
consented pics → Ready for post; past + host, no pics → Pics
needed with credit/hours recorded; past without host `400`;
future/today + host → Confirmed; future without host → Needs a
family. `notify` defaults ON future/today, OFF past. Repeat
saves return the same Signup without double credit. Response
`201 {shift_id, date, status, lifecycle_stage, derived_status,
reused_existing, warnings, credited_family_ids, total_meals,
shelter_ids}`.

### Host plan

`PATCH /shifts/<id>/host-plan/` — host family or organizer.
Body (all optional): `{cooking_location_type: home|other,
cooking_location_text, pickup_time, pickup_place, pickup_note,
delivery_help_needed, delivery_open, contributors_open,
contributor_cap (null = no cap), payment_scope:
family_default|signup_only, signup_zelle_handle,
signup_venmo_handle, signup_paypal_handle,
signup_payment_display_name}`. Family-default handles change
only when `payment_scope` is `family_default` and
`zelle_handle`/`venmo_handle`/`paypal_handle`/
`payment_display_name` are sent explicitly. Cap below current
contributors is `400`. Material changes notify the team;
closing delivery/contributor joins notifies organizers.
Shift payloads carry `host_plan`: Ring 1 sees toggles, cap,
counts, cooking home-vs-other, shelters/meals and handed-over;
pickup time/place/note, other cooking place and payment scope
are Ring 2/3 only. `payment_handles.scope` says which handles
are shown. `POST /shifts/<id>/handed-over/`
`{handed_over?: bool}` — host/organizer marks food handed over
(team notified) or undoes it.

### Team invites

`GET /shifts/<id>/team-invites/` — host family or organizer.
Pending invite count and role-open state only; named invite
history, declines and expiry stay organizer-only (Ring 3).
`POST /shifts/<id>/team-invites/` `{family_ids, role:
contributor|delivery}` — host/organizer named invites. Respects
host-plan open toggles and contributor cap, caps pending host
invites at 10, never invites blocked or (unless debug test data
is ON) test families, and never re-invites a terminal invite.
An invite is for that one role; nobody is added until the
family accepts. When a pending invitee accepts as host, the
other pending invitees are notified they may choose a remaining
open role (contributor/delivery) or decline; they are not
auto-added.

### Message team and activity

`POST /shifts/<id>/message-team/` `{preset}` — host family or
organizer. Presets only (`menu_ready`, `pickup_changed`,
`supplies_needed`, `running_late`, `thank_you`), inbox + push
(WhatsApp only via the approved Utility `signup_update`
template when configured, never Marketing), limited to 3 a day
per Signup. `GET /shifts/<id>/activity/` — Signup team and
organizers only (Ring 2): material changes (host plan, team
invite counts, message-team presets, handed over) with actor
family and time. No payment handles, addresses, phones, minor
names, or invite decline history in the log.

### Wrap up preview; organizer direct edits (Simplify 4)

`GET /shifts/<id>/thank-you-preview/` — host family or
organizer: effective caption and selected consented pics.
Preview only; an organizer still selects, edits and posts.
`POST /shifts/<id>/thank-you-preview/flag-pic/` `{photo_id,
reason?}` — host flags a pic for removal; the flag shows in the
organizer post editor and does not deselect the pic.
No change requests (Kamal, Jan 1 2027): host messages
organizers outside the app; organizer edits directly.
`PATCH /shifts/<id>/organizer-edit/` `{date?, meals_needed?,
shelter_shift_id?}` organizer only: date moves the grouped
Signup (conflict 409 plain), meals edits one shelter row,
team notified. `POST /shifts/<id>/add-shelter/` `{shelter_id,
meals_needed?}` organizer only: reuse that day's unassigned
Signup (pending invites cancelled) or create one; refuse 409
if it already has a family. `POST /shifts/<id>/cancel/`
organizer only: soft-cancel grouped Signup (history/pics
stay, offers close, team notified); hard delete remains
`DELETE /shifts/<id>/`. `POST /shifts/<id>/remove-team-member/`
`{family_id, role}`: host removes contributor/delivery (never
host/self), organizer removes anyone; removed family notified.
