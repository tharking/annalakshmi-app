# Data model

Entities, relationships, and state lifecycles for Annalakshmi. This is
the shared vocabulary for backend models, the API ([api.md](api.md)),
and the mobile app. Field lists are the important fields, not an
exhaustive schema — the Django models and migrations are the source of
truth once built. Privacy classification for each entity is in
[privacy.md](privacy.md).

## Entity-relationship overview

```mermaid
erDiagram
    PROGRAM ||--|{ SHELTER : "has (shelter = one program)"
    PROGRAM ||--o{ PROGRAM_MEMBERSHIP : "families join (many programs ok)"
    FAMILY ||--o{ PROGRAM_MEMBERSHIP : joins
    PROGRAM ||--o{ PROGRAM_SUPERVISOR : "managed by"
    USER ||--o{ PROGRAM_SUPERVISOR : supervises
    PROGRAM ||--|| PROGRAM_CHANNEL_CONFIG : "own WhatsApp/FB/IG"
    USER ||--o| FAMILY_MEMBER : "is (adults)"
    FAMILY ||--|{ FAMILY_MEMBER : has
    FAMILY ||--o{ SHIFT_OFFER : receives
    FAMILY ||--o{ WAITLIST_ENTRY : joins
    FAMILY ||--o{ PARTY_JOIN_REQUEST : requests
    FAMILY ||--o{ SERVICE_RECORD : earns
    SHELTER ||--|{ SHIFT : hosts
    SHIFT ||--o{ SHIFT_OFFER : "offered via"
    SHIFT ||--o| COOKING_PARTY : "fulfilled by"
    SHIFT ||--o| DELIVERY_RUN : "delivered by"
    COOKING_PARTY ||--o{ PARTY_JOIN_REQUEST : receives
    COOKING_PARTY }o--|| FAMILY : "hosted by"
    MENU ||--o{ COOKING_PARTY : "cooked from"
    DELIVERY_RUN ||--o{ PHOTO : has
    COOKING_PARTY ||--o{ PHOTO : has
    SHIFT ||--o| RECOGNITION_POST : "celebrated in"
    SHELTER ||--o{ AWARD : "ranked in"
    FAMILY ||--o{ AWARD : earns
    IMPORT_BATCH ||--|{ IMPORT_ROW : contains
    USER ||--o{ OTP_CHALLENGE : "signs in with"
```

## Entities

### Program

One supervisor-run service (Annalakshmi = Annalakshmi by Sewa Seattle, slug
`sewa-annalakshmi`, the seeded default). Fields: name, unique slug,
description, city/region, branding (brand name, tagline, logo URL),
`is_active`, `is_default`. **ProgramMembership** links families to
programs (a family may join several; status active/removed, joined
via signup link/app/supervisor/seed). **ProgramSupervisor** links a
user to a program they manage (shelters, volunteers, channels);
only a global admin appoints supervisors. **ProgramChannelConfig**
(1:1) holds the program's WhatsApp/FB/IG settings with tokens
Fernet-encrypted (`*_enc` columns), write-only via API, plus
**ChannelConfigAuditLog** (who changed which fields, when — never
values). A shelter belongs to exactly one program
(`Shelter.program`, name/slug unique per program); shifts, offers,
parties, recognition, imports, notification logs, awards,
and service records inherit program via shelter (parties/
recognition/imports also store it directly for shelter-less rows).
The menu library stays global/shared.

### User

A person who can sign in. Identity is the WhatsApp phone number.

| Field | Notes |
| --- | --- |
| `phone` | E.164, unique; the login identity |
| `display_name` | As shown to coordinators/party members |
| `role` | `volunteer`, `coordinator`, `admin` |
| `whatsapp_opt_in_at` | Consent timestamp for WhatsApp messages |
| `is_active`, `created_at`, `last_login_at` | Standard account fields |

### OtpChallenge

One sign-in attempt. Store the code **hashed**, never in plain text.

| Field | Notes |
| --- | --- |
| `phone`, `code_hash` | Lookup by phone; compare hash |
| `expires_at`, `attempts`, `consumed_at` | Short TTL, attempt cap, single use |
| `provider` | `console` (dev) or `whatsapp` |

### Family

The scheduling unit. Registration is optional but recommended; a solo
volunteer is a family of one for scheduling purposes.

| Field | Notes |
| --- | --- |
| `name` | e.g. "Sharma Family" (display/recognition name) |
| `primary_contact` | FK to User; receives offers/reminders |
| `preferred_shelter` | Retired main-shelter FK, always null (cleared by shelters 0005 backfill; column dropped in a follow-up). Families map to nearby shelters via ShelterVolunteer rows |
| `home_area` | Coarse area only (city/neighbourhood), **not** a street address on the family record |
| `joined_at`, `is_active` | Lifecycle |

### FamilyMember

| Field | Notes |
| --- | --- |
| `family` | FK |
| `user` | FK, nullable — only verified adults have a login |
| `name`, `relationship` | e.g. spouse, son, daughter, parent |
| `phone` | Adults verify their own phone before it is used |
| `is_minor_override` | Child-under-18 flag; minors are never contacted or displayed directly. Deprecated DOB/FB/IG columns remain unread one release, dropped in follow-up |
| Consent opt-outs | `hide_phone` / `no_tagging`, both OFF by default (granted = opted out) |
| `profile_completed_at` | Null while finish-later fields are outstanding |

### FamilyJoinRequest

A signed-up user asks to join an existing family (found by name
search; search never exposes or matches phone numbers). Any adult
member of the target family approves/declines in-app or on WhatsApp.
Approval merges the requester's one-adult family (history included)
into the target family; the requester family row is deleted by the
merge, so name snapshots keep the request readable.

| Field | Notes |
| --- | --- |
| `requester_user`, `requester_family` | Who asked; family FK is `SET_NULL` (merge deletes it) |
| `target_family` | The family asked to join |
| `requester_name`, `requester_family_name` | Display snapshots, never a phone |
| `relationship`, `message` | Optional; relationship applies on approval |
| `adults_joining`, `children_joining` | Headcount snapshot for the approver; children's names never shown |
| `status` | `pending` → `approved` / `declined` / `withdrawn` / `expired` (14 days, lazy expiry); one pending request per user (unique constraint) |
| `expires_at` | Created + 14 days; a late decision is refused and the requester may ask again |
| `decided_by_member`, `decided_via`, `decided_at` | Adult member who decided, `app` or `whatsapp` |

### FamilyInvite / OnboardingState (Dec 27 2026)

`FamilyInvite`: 1-year single-use invite link, SHA-256 token hash only.
`family` set = family invite (direct add on redeem, no approval);
`family` null + `program` set = organizer invite (joins the program).
Optional invited number binds redemption by `invited_phone_hash` only
(never stored plain); a forwarded invite opened by another number is
ignored. After OTP sign-in the server matches live invites by that
hash and presents the context confirmation (`matched_by: "number"`),
so the token never has to reach the device -- downloading the app
separately or losing the link still lands on the same confirmation.
Family invites win over organizer invites, oldest first, one at a
time; already-joined/already-in-family/established-family invites
stay dormant. `Program.requires_organizer_invite` (default off) makes a
program invite-only for new volunteers; an organizer adding someone by
phone counts as the invite.
`redeemed_by/at`, `revoked_at` make it single-use.

`OnboardingState`: one row per login persisting onboarding progress
(first/last name, name/program/family completion and skip timestamps,
`family_mode`, `completed_at`) plus unconfirmed link context as row
references (program / family invite / Signup invite, never raw
tokens). Incomplete onboarding reprompts on every launch; skipped
steps resume from Home/Profile. Completion is also derived for
pre-existing families (claimed record, other members) so long-time
volunteers never re-enter the wizard.

### Shelter

Starting five: Porchlight, Helen's Place, Auburn Shelter, Friends of
Youth, Sophia's Way. New shelters are added as data (add-a-shelter
flow), never as code.

| Field | Notes |
| --- | --- |
| `name`, `slug` | Unique slug for links/API |
| `address`, `delivery_instructions` | Shown to the assigned delivery family, not public by default |
| `contact_name`, `contact_phone` | Shelter-side contact; coordinator-visible |
| `meal_count` / capacity notes | How many meals, dietary constraints |
| `is_active` | Inactive shelters keep history but get no new shifts |

### Shift

One Signup cook-and-delivery slot at one shelter.

| Field | Notes |
| --- | --- |
| `shelter`, `date` | Unique together with slot if a shelter ever has two |
| `status` | See lifecycle below |
| `assigned_family` | FK, nullable until accepted |
| `menu` | FK, nullable until chosen |
| `notes` | Coordinator notes |

Shift auto-cancel fields: `cancel_reason` (`no_host_found`/`no_delivery_found`, blank otherwise) + `cancelled_at`, set by the daily cron on the whole grouped Signup after the 7-day grace week; invite rows are retained (cancel, never delete). Closing a whole shelter sets `shelter_closed` on the Signups it cancels, and `/shifts/generate` puts those back, open and with no team, once the shelter is active again.

### ShiftOffer

Invite + assignment record. Roles: `cook` (host), `contributor`
(cap 8 families per Signup), `delivery`, `cook_delivery`
(host+delivery). Invite fields: `source`
(manual/organizer/auto/link/unknown), `invited_by`, `expires_at`
(3 days or Signup date), `reminders_sent`, `terminal_reason`
(declined/skipped/expired/cancelled/alternate_taken),
`accepted_role`. A family with a terminal invite for a Signup is
never invited to it again; manual self-signup stays allowed.
Pending invites migrate to the primary when shelters club.
Phase 2: auto top-up target 3 pending per no-host Signup, expiry
3 days, reminders day 1/day 2 (`reminders_sent` capped at 2).
Program/family auto knobs (gap, quarter cap, wait, cadence) were
removed; only `Program.auto_scheduling_enabled` (kill switch)
remains. `ProgramChannelConfig.whatsapp_signup_invite_template`
holds the approved invite template name once Meta approves it.

### SignupInviteLink / SignupInviteLinkRedemption (Phase 4)

Generic organizer share link for one primary Signup:
`token_hash` (SHA-256 only; raw token shown once at
create/rotate), `shift` (primary), `program`, `role_intent`
(any/host/contributor/delivery), `label`, `expires_at`
(default min(7 days, Signup date end)), `max_uses` (default
10; null = unlimited), `uses`, `revoked_at`, `created_by`,
`is_shared`. The one-tap shared link (`is_shared`, one active
per primary Signup) is created on first tap and reused after:
any role, 365-day expiry, unlimited uses, auto label. Its token
is derived (HMAC with `SECRET_KEY` over the link id) so reuse
recomputes the same URL; still only the hash is stored. Revoke
or expiry makes the next tap mint a fresh shared link. Status
(active/expired/revoked/exhausted) is derived. Redemption
claims a use with a conditional update inside the team-join
transaction, so max uses cannot be overshot and a filled role
burns no use. Every signed-in attempt writes a
`SignupInviteLinkRedemption` audit row (family, role, outcome
accepted/already_team/blocked/role_filled/link_inactive,
`joined_program`, offer); a non-member family joins the
program on redemption (`joined_via=invite_link`).


An offer of a shift (plus alternates) to a family. The fairness record.

| Field | Notes |
| --- | --- |
| `shift`, `family` | The offered slot and recipient |
| `alternate_shifts` | Up to 3 alternate Shift FKs offered alongside |
| `status` | See lifecycle below |
| `sent_at`, `responded_at`, `expires_at` | WhatsApp + in-app share this state |
| `channel` | Where the response came from (`whatsapp`, `app`, `coordinator`) |
| `ranking_snapshot` | Why this family was offered (services in window, last served, …) for fairness questions |

### WaitlistEntry

| Field | Notes |
| --- | --- |
| `family`, `shelter` | Shelter nullable = any shelter |
| `joined_at`, `status` | `waiting`, `offered`, `placed`, `withdrawn`, `expired` |
| `earliest_date`, `notes` | Availability constraints |

Historical only: the waitlist was removed Dec 24, 2026. Rows are
kept for history; no new entries are created and old endpoints
return 410.

### CookingParty (internal mirror, legacy)

Internal mirror row for a hosted Signup (host address/menu/total
meals for grouped Signups and historical service records). Not a
user-facing entity since Dec 28, 2026: joining is instant
contributor, unlimited, no guest cap or host approval. Legacy
accepted `JoinRequest` guests were converted to contributor
`ShiftOffer` rows and pending asks closed by migration 0022.

### DeliveryRun

Pickup-to-shelter tracking for a shift.

| Field | Notes |
| --- | --- |
| `shift`, `family` | Who is delivering |
| `status` | See lifecycle below |
| `pickup_at`, `delivered_at` | Timestamps set by status transitions |
| `shelter_contact_confirmed` | Handoff confirmation |
| `notes` | Issues (late, shelter closed, …) |

### Photo

| Field | Notes |
| --- | --- |
| `party` / `delivery_run` | What it belongs to |
| `image`, `caption`, `uploaded_by` | File in media storage |
| `consent_confirmed` | Required before recognition use; minors need guardian consent |
| `selected_for_post`, `post_sort_order` | Thank-you post selection/order (one post per primary Signup; deselect is post-local and reversible). Effective selection also requires `consent_confirmed`, rechecked on read/save/post |
| `is_public` | Only public photos may appear in recognition posts |

Shift thank-you caption: `thank_you_caption` (organizer-edited text; blank = auto caption generated on read; frozen final text after posting), `thank_you_caption_edited_by/at`, and `thank_you_caption_auto_snapshot` (auto caption at edit time, the `details_changed` basis).

### RecognitionPost

| Field | Notes |
| --- | --- |
| `shift`, `shelter` | What is being celebrated |
| `text`, `photos` | Generated draft, coordinator-edited before posting |
| `named_families` | Who is thanked (consent-checked) |
| `signup_link` | Public signup deep link with shelter/campaign parameters |
| `status` | `draft`, `approved`, `posted`, `archived` |
| `posted_at`, `external_url` | Where it went live |

### ServiceRecord

The countable unit for fairness and awards. Created when a family
completes a cook+delivery, joins a party, or an imported past meal is
approved.

Normally that is the Delivered tap. If nobody tapped it, the same
credit is recorded when the host submits pictures and details, or an
organizer marks the Signup ready without pictures or posted. The date
passing alone never records service, so a no-show can still be
recorded until then. A Delivered tap after that never moves the
Signup back to Waiting for pics.

One credit per family+shelter+date, whatever recorded it first
(issue #13, Kamal Dec 25 2026): imported meals are authoritative,
completing in-app links the existing imported record instead of
creating a second one, and importing after in-app completion is a
duplicate. History shows credited meals once; the Signup meal
target is what the shelter asked for, not the family's credit.
Program-wide totals sum per-family credit (cook and delivery both
full credit), so they are "meals credited", not unique meals
delivered. Thank-you level counts Signups served in 12 months.

| Field | Notes |
| --- | --- |
| `family`, `shelter`, `date` | Who, where, when |
| `kind` | `cook_delivery`, `cooking_party_join`/`cooking_party_host` (historical), `imported` |
| `source` | FK to Shift / historical party / ImportRow for audit |
| `verified_by` | Coordinator who confirmed completion |

### Award

Computed per shelter over a rolling 12-month window; stored as a
snapshot so a published award does not silently change.

| Field | Notes |
| --- | --- |
| `shelter`, `family` | Ranked pair |
| `period_start`, `period_end` | Rolling window used |
| `service_count`, `rank` | Inputs and result |
| `tier` | `platinum` (top 5), `gold` (next 10), `silver` (rest) |
| `computed_at` | Recompute creates a new snapshot |

Tie handling must be explicit and tested (e.g. tied families share a
tier boundary rather than an arbitrary cut). Coordinators own the rule.

### ImportBatch / ImportRow

Past-meals import with approval.

| Field | Notes |
| --- | --- |
| `uploaded_by`, `source_name`, `status` | Batch lifecycle below |
| Row: `raw_data` | As uploaded, for audit |
| Row: `matched_family`, `matched_shelter`, `date` | Parsed/matched values |
| Row: `status` | `pending`, `duplicate`, `conflict`, `approved`, `rejected` |
| Row: `conflict_reason`, `decided_by`, `decided_at` | Why it needs a human |

Approved rows create ServiceRecords (`kind=imported`). Duplicates
(same family/shelter/date already recorded) and conflicts (ambiguous
family match, date clash) never auto-approve.

## State lifecycles

### Shift

```mermaid
stateDiagram-v2
    [*] --> open: generated
    open --> offered: offer sent
    offered --> assigned: family accepts
    offered --> open: declined / expired
    assigned --> confirmed: reminder acknowledged
    assigned --> open: dropout (replacement flow)
    confirmed --> completed: delivery done
    confirmed --> cancelled: coordinator cancels
    open --> cancelled: coordinator cancels
    completed --> [*]
    cancelled --> [*]
```

### ShiftOffer

```mermaid
stateDiagram-v2
    [*] --> sent
    sent --> accepted: Yes (app or WhatsApp)
    sent --> declined: No
    sent --> alternate_chosen: picks 1 of 3 alternates
    sent --> expired: no reply by deadline
    sent --> withdrawn: coordinator / shift filled
    alternate_chosen --> [*]: new offer/assignment for chosen date
    accepted --> [*]
    declined --> [*]
    expired --> [*]
    withdrawn --> [*]
```

Accepting (or choosing an alternate) assigns the shift, creates the
delivery run, and withdraws competing offers for that
shift. Declining records the reason if given — it must not punish the
family in future ranking beyond the documented fairness rules.

### DeliveryRun

```mermaid
stateDiagram-v2
    [*] --> scheduled
    scheduled --> picked_up
    picked_up --> en_route
    en_route --> delivered
    scheduled --> cancelled
    picked_up --> issue: problem reported
    en_route --> issue
    issue --> delivered: resolved
    delivered --> [*]
```

### ImportBatch

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> previewed: parsed, dedupe + conflicts flagged
    previewed --> approved: coordinator approves rows
    previewed --> rejected: coordinator rejects batch
    approved --> [*]: ServiceRecords created
```

## Sewa Feed tables (shifts)

- `FeedEvent` — one program activity card: `program`, primary
  `shift` (nullable), `actor_family`/`actor_user` (nullable),
  `kind`, server-generated `headline`/`detail`, allowlisted
  `payload` (role/slot, count, total meals, dates, shelter/linked
  shelter names, menu names, actor label only), `dedupe_key`
  (unique per program when set: retries, grouped mirrors and
  backfill never duplicate), `coalesce_key` (photos, supply
  claims, menu edits and slot reopenings fold into the recent
  card, bumping `last_activity_at`), `hidden_at`/`hidden_by`
  (soft delete by organizer, Signup host, or person/family in
  the activity), and a many-to-many to consented `Photo` rows
  (consent and Signup rechecked on every read).
- `FeedHeart` — one per `(event, user)`; optional `family` for the
  family display name/avatar in previews.
- `FeedComment` — `event`, `author_user`, optional
  `author_family`, `body`, soft delete (`deleted_at`/`deleted_by`)
  by the author or an organizer.

Feed ordering is keyset on `(-last_activity_at, -id)`; hearts on
`(-created_at, -id)`, comments on `(created_at, id)`. Backfill is
lazy and idempotent: the first feed fetch for a program with no
cards derives capped recent cards (accepted joins,
menu/supplies/contributions open, supply claims, consented
photos, delivered, thank-you ready/posted) from source timestamps,
using the same dedupe/coalesce keys as live emission. Signup
creation is never a feed event.

## Invariants worth testing

- A shift has at most one assigned family; competing offers are
  withdrawn on acceptance.
- A host address is never serialised to anyone except the host,
  coordinators, and the joined Signup team.
- Minors have no login, receive no messages, and are not named/photo'd
  publicly without guardian consent.
- ServiceRecords are created exactly once per completed service,
  including approved imports (idempotent re-approval).
- Award tiers: top 5 Platinum, next 10 Gold, rest Silver, per shelter,
  rolling 12 months, deterministic tie handling.
- A feed card never carries payment handles/amounts, phones/emails,
  addresses/ZIP, shelter contact/notes, member/minor names, raw
  attendees/captions, supply line keys/quantities, or reasons; only
  program-role holders can read a program feed (no default fallback).
- Fairness target: offers trend each family toward 2–3 services/year;
    have never served, unless coordinators override with a recorded
  reason.


## Telemetry Phase A tables (core)

- `ClientError` — scrubbed JS crash report: hashed family id
  (HMAC, never phone/name), error type/message/stack, screen,
  app version/build/OTA id, platform/OS. 90-day retention.
- `TelemetryEvent` — allowlisted usage event (`app_open`,
  `screen_view`, `signup_started/completed`, `invite_accepted/
  declined/skipped`, `alternate_date_picked`, `menu_set`,
  `supply_claimed`, `photo_uploaded`, `otp_requested/verified`,
  `ota_applied`, `api_error`) with allowlisted properties only,
  hashed family id, app version/build/OTA, platform, clamped
  client `occurred_at`. 90-day retention.
- `RequestStat` — aggregated API stats, one row per hour bucket +
  route pattern + method + status, with count/total/max ms and a
  duration histogram for approximate p50/p95. No ids, query
  strings, or bodies. 90-day retention.
- `Consent.kind = diagnostics_off` — diagnostics opt-out;
  `granted=True` means off, enforced at ingest server-side.

## Host plan fields (Shift, Jan 1 2027)

`cooking_location_type/text`, `pickup_time/place/note`,
`delivery_help_needed`, `delivery_open`, `contributors_open`,
`contributor_cap` (null = no cap), `payment_scope`
(`family_default`|`signup_only`) with `signup_*_handle` +
`signup_payment_display_name`, `handed_over_at/by`. Stored on
the primary Signup; linked shelters keep only shelter + meals.
Pickup/other-location/payment values are Ring 2 in serializers.

## Simplify fields (Shift, Jan 1 2027)

`menu_text` (host-typed menu, Ring 1, blank = arranging outside
the app; migration 0034 backfills it from chosen `menu_items`
names on `menu_mode=in_app` Signups only, so a hidden stored
menu is never revealed). `supply_list` lines are editable
anytime except a cancelled Signup. `row_status` is computed on
read (not stored) per detail row; see `docs/api.md`.
