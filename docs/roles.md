# Roles: program-first, user ≠ volunteer

Kamal's role model (Dec 20, 2026). App use starts with **selecting a
program**; capabilities follow the role(s) held **in that program**.
The same person can be supervisor in program A, coordinator of one
shelter in program B, and a plain volunteer in program C.

## Presentation: Organizer vs Volunteer (two levels)

Users only ever see two levels. A **supervisor** OR a **coordinator**
(or a global admin) is presented simply as an **Organizer**; everyone
else with a membership is a **Volunteer**. There is no Lead/Shelter
organizer distinction in any label, screen, or API display field.
The backend permission model below is unchanged — supervisor and
coordinator remain distinct backend roles — and the only functional
differences surfaced are shelter scope (all shelters vs. own
shelters) and setup access (adding shelters, uploading volunteers,
channel config, appointing organizers), because those decide which
screens and actions exist.

API presentation fields (on `programs/mine/`, `auth/me/`
`programs[]` + `program_roles[]`, and `home-summary/`):
`display_role` (`organizer` | `volunteer` | null),
`display_role_label` (`Organizer` | `Volunteer`), `is_organizer`,
`can_manage_setup` (supervisor/admin), and `organizer_shelter_ids`
(every shelter for a supervisor/admin, own shelters for a
coordinator). `auth/me/` also carries a top-level `is_organizer`.
Backend fields (`roles`, `my_role`, `is_supervisor`,
`is_coordinator`, `coordinator_shelter_ids`) remain for permission
checks and existing clients; new UI labels from the display fields.
An organizer who also volunteers presents as Organizer and keeps
full volunteer capability. Imported organizers
([import-real-data.md](import-real-data.md)) receive both backend
roles, so they are Organizers for all shelters with setup access.

## User vs volunteer

- **User** = login identity only (phone + WhatsApp OTP). Signing in
  creates a user and nothing else — no family, no volunteer profile is
  forced.
- **Volunteer** = an explicit per-program membership
  (`ProgramMembership`) of a **family** (the volunteering unit, linked
  to one or more users optionally via family members). Volunteer
  capabilities (apply for shifts, claim replacements, join shelters,
  host/join cooking parties) require active membership in
  that program.
- A **supervisor** may supervise a program while not being a volunteer
  there or anywhere; a **coordinator** likewise. They never appear in
  volunteer lists or scheduling ranking for a program they have not
  joined as volunteers. `GET /auth/me/` works with `family_id: null`
  and reports `program_roles` (roles + coordinator shelter ids per
  program), `volunteer_program_slugs`, and
  `supervised_program_slugs`; `GET /programs/mine/` carries `roles`,
  `my_role` (highest), and `coordinator_shelter_ids` per program.
- Multiplicity: **multiple supervisors per program**, **multiple
  coordinators per shelter**; a coordinator may coordinate several
  shelters, a supervisor several programs. No single-owner assumption.
  Appointing/removing **supervisors is global-admin only** (a supervisor
  cannot mint or remove peers; the last active supervisor cannot be
  removed). Appointing/removing **shelter coordinators** is done by the
  program supervisor (or admin), by phone — creating a login user if
  needed, never a family/volunteer profile.

## Volunteers who are not users (phone-only)

A volunteer/family record can exist in a program with **no login
account**: supervisors/coordinators create or CSV-upload them by phone,
they get shifts, and scheduling/awards/service records treat them
identically. WhatsApp offer/confirmation/reminder messages to a
phone-only family include a **secure action link** (generated at send
time; console provider logs it in dev) to a public, mobile-friendly,
program-branded page — no app/account — where they can view/download
the cooking-party invite card, upload pictures (consent required),
and approve/decline join requests to their party (requester first
names only; host address shown only on the host's own link).

Link safety: 256-bit bearer token, **SHA-256 hash at rest** (raw token
only in the WhatsApp message), scoped to one volunteer + one
party/shift + explicit action set (`view_invite`, `upload_photos`,
`manage_join_requests`), expires 3 days after the service date,
revocable by host/coordinator/supervisor
(`POST /action-links/<id>/revoke/`, list/create via
`/parties/<id>/action-links/`), rate-limited per token+IP, and
invalid/expired/revoked/wrong-scope tokens all return the same generic
404 (no enumeration). Hosts/coordinators can also mint a fresh link
from the API; the URL is returned once.

If that phone later signs up via OTP, the existing volunteer record is
**claimed** (linked to the new user, history/memberships preserved)
instead of duplicated — OTP proves phone ownership. The non-user path
remains fully functional end-to-end with zero account creation, and
claiming never breaks assignments, party hosting, or history.

### Promotion to user: self-service

Once claimed, the volunteer has full self-service: join other
shelters (`POST /shelters/<id>/join/` after joining that shelter's
program) and other programs (`POST /programs/<slug>/join/`, or the
signup-link `program_slug`/`shelter_slug` on OTP verify, or
`POST /families/` with `program_slug` — all add membership to the
**same** family, so program A history is preserved when joining
program B); see full own history across programs
(`GET /me/history/` — past/future shifts, offers, service records,
award standing per program); update the family profile
(`PATCH /families/me/`), member FB/IG IDs and consents
(`PATCH /families/me/members/<id>/`,
`POST /families/me/members/<id>/consents/`); and change phone number.

**Phone change is verified, never a direct edit** (a linked member's
phone cannot be PATCHed): `POST /me/phone-change/request/` sends a
WhatsApp OTP to the new number (console in dev; program resolution:
explicit slug, else first volunteer membership, else supervised
program, else env/default account); `POST /me/phone-change/verify/`
switches the login and linked/primary member phone atomically,
keeping history/memberships/assignments, revoking outstanding action
links sent to the old number (fresh ones are issued as needed),
audit-logging the change and notifying both numbers. The old number
no longer signs in to the account. If the new number belongs to
another account or to a claimed/unclaimed volunteer record, the
change is rejected `409` with a clear code at request and re-checked
at verify — no silent merge. Rate limits, expiry and attempt limits
reuse the login OTP machinery.

**Claim conflicts are surfaced, never merged.** If the signup phone
matches record(s) already claimed by a different login, several
records share the phone (ambiguous — none auto-claimed), or the user
already belongs to another family, the user proceeds as their own
account without that history and a `VolunteerClaimConflict` is
flagged to the supervisors of the involved programs (and global
admin): `GET /programs/<slug>/claim-conflicts/`, resolved manually
via `POST …/claim-conflicts/<id>/resolve/`. The verify response
carries only `claim_conflict: true`, never another family's details.

## Capability matrix

| Capability | Supervisor (own program) | Shelter coordinator (own shelter) | Volunteer (member family) |
| --- | --- | --- | --- |
| Add/edit shelters | ✅ | ❌ | ❌ |
| Appoint/remove shelter coordinators | ✅ | ❌ | ❌ |
| Appoint/remove supervisors | ❌ (admin only) | ❌ | ❌ |
| Upload (CSV preview/confirm), edit, remove/delete volunteers | ✅ | ❌ | ❌ |
| Program roster (all shelter shifts, who does which) | ✅ | own shelter shifts only | own offers |
| Per-volunteer past/future shift history | ✅ | ❌ | own family |
| Channel config (WhatsApp/FB/IG) + test actions | ✅ | ❌ | ❌ |
| Shift assignments (assign/reassign/unassign cook & delivery) | ✅ | ✅ own shelter | ❌ |
| Add/delete single shifts | ✅ | ✅ own shelter | ❌ |
| Shelter-volunteer mapping for scheduling | ✅ program-wide | ✅ own shelter | join/leave self |
| Program volunteer list (`GET /programs/<slug>/members/`) | ✅ | ✅ own program, read-only, privacy-safe (family id/name, membership status, shelter mappings; no phone/email/social/address) | ❌ (`403` in own program, `404` other program) |
| Shelter menus/recipes (selection from global library) | ✅ | ✅ own shelter | read |
| Approve/edit/reject FB/IG recognition posts | ✅ program-wide | ✅ own shelter | ❌ |
| Publish approved posts via providers | ✅ | ✅ own shelter | ❌ |
| Join/leave shelters, apply for open shifts/runs | only if also volunteer | only if also volunteer | ✅ |
| Host party (invite card); guests join instantly as contributors | only if also volunteer | only if also volunteer | ✅ host |
| Photo upload (party/run linked, consent) | ✅ | ✅ | ✅ |
| Request replacement, claim open replacements | only if also volunteer | confirm for own shelter | ✅ |

A coordinator listing program volunteers is read-only: adding, editing,
importing, or removing volunteers stays supervisor-only. The list never
carries phone/email/social/address; a coordinator who needs a
family's phone for their own shelter uses that shelter's
volunteer-mapping endpoint, where it is already allowed. A volunteer
reads their own shelter join state via `GET /me/shelter-mappings/`
(across all joined programs; left shelters shown as `joined: false`).

Supervisor access to coordinator actions is deliberate (a supervisor
can fix any shift in their program); the reverse never holds.
Cross-program access returns `404` (other programs are invisible);
wrong-role access inside your program returns `403`.

## Documented behaviors

- **Signing up confirms instantly.** There are no asks to serve:
  an open role confirms for the first family in, and joining a
  cooking party as a contributor confirms instantly too (cap 8,
  capacity, blocked/past/full guards; host notified, address
  shared with the team after joining). Application
  approve/reject/withdraw and host join accept/decline endpoints
  return 410.
- **Cook and delivery are separate slots**; one family may hold both
  (`cook_delivery`) or two families split them. Assignment syncs the
  offer, delivery run, cooking party (host = cook family), and shift
  status. Reassigning one slot of a `cook_delivery` family leaves them
  the other slot.
- **Replacement:** requesting one opens a claimable request while the
  original family **stays assigned** until a claim is confirmed by the
  original family or the coordinator — a shift is never silently
  unstaffed. Claim → confirm/decline; first claim wins.
- **Recognition posts publish only after approval** by the shelter
  coordinator (own shelter) or supervisor (program-wide), and even
  then only under triple safety (channel enabled + live mode +
  credentials; dry-run logs only).
- **Channel tests:** supervisor-only, audit-logged. WhatsApp tests go
  to the supervisor's own phone only. Dry-run/console simulates with
  no network call. A live Facebook/Instagram test publishes a public
  post, so it additionally requires `{"confirm": true}`.
- **Volunteer CSV upload** is preview-then-confirm (stateless;
  dedupe by phone re-checked at confirm). Columns: `name, phone,
  email?, shelter?` (shelter name/slug in this program; also maps
  the family to that shelter), `whatsapp_opt_in_basis?`,
  A `date_of_birth` column, if present, is ignored.
  Reports created/queued/errors; duplicate phones queue for merge
  review (below), never silent skip/merge.
- **Deleting a volunteer** soft-removes the membership by default;
  hard delete (`?hard=true`) only when the family has no service/shift
  history and no other program/role ties, else `409` with reasons.
  The login user is kept, just unlinked.
- **Scheduling ranking** only ever ranks active volunteer member
  families of the shelter's program; mapped shelter volunteers rank
  ahead (preferred first), mapped-ineligible families are excluded.


## WhatsApp guardrails for non-user volunteers

Meta policy guardrails (Kamal, Dec 20 2026), implemented in
`apps/communications/optin.py` + `batches.py`:

- **No organizer consent UX (Kamal, Dec 23 2026):** WhatsApp
  agreement is implied by sign-in (the code arrives on WhatsApp)
  and by no opt-out after the welcome message. Organizer list,
  detail, add, and upload screens show no consent status or
  attestation controls at all. The family toggles WhatsApp
  messages itself in its profile (off stops program messages,
  membership stays; on is its own re-opt-in and clears even a
  STOP). STOP/LEAVE protection is unchanged. Volunteer list rows
  show only family (tap name to edit profile), member names, days
  since last Sunday, Signups in the last 12 months, and main
  shelter if any.
- **Opt-in record per family per program** (`WhatsAppOptIn`):
  `unknown | attested | confirmed | opted_out`, with basis/source,
  timestamp, and recorded_by, plus an append-only event audit.
  Existing volunteers already agreed to WhatsApp coordination, so
  the default strictness is **attestation allowed**: supervisor CSV
  upload/create captures the attestation basis (per-row
  `whatsapp_opt_in_basis` column, a confirm-level basis covering all
  rows, or `attest_whatsapp_opt_in: true` for the standard basis —
  preview returns `suggested_whatsapp_opt_in_basis` to pre-fill).
  Without a basis the status is `unknown`. A supervisor can tighten
  their program in channel settings to **confirmation_required**
  (`whatsapp_opt_in_strictness`), after which only confirmed
  opt-ins receive business-initiated shift messages.
- **Enforcement** (shift/offer/reminder messages): opted-out always
  blocked; unknown blocked; attested blocked under
  confirmation_required. Blocked attempts are logged
  (`NotificationLog status=blocked`, reason in payload) for
  supervisor visibility; reminders are not marked sent, so a later
  re-opt-in still gets them. OTP login codes are user-initiated
  authentication and unaffected. Supervisor volunteer lists expose
  `whatsapp_opt_in` (status/basis/attester/scheduling mode/welcome
  batch state); coordinators see status + scheduling mode only.
- **Welcome message + staged trial sending.** Each added volunteer
  receives a WhatsApp welcome: added to the program's approved
  volunteers list, will receive messages to sign up for
  volunteering, reply **YES** to stay in the program,
  **MANUAL** to opt out of auto-scheduling, **LEAVE** to opt out of
  the program, **STOP** to stop all messages (template quick-reply
  buttons carry the same keywords). Welcomes for an uploaded list
  are staged to protect the WhatsApp account: only the first trial
  chunk sends (default 10, `whatsapp_trial_batch_size` per program),
  then sending pauses; the next chunk never auto-sends. Trial
  selection goes **most recently active first** (latest verified
  last-served date at this program's shelters), then volunteers
  with no last-served date, stable tie-break by queue order — the
  recently active are the canaries, stale numbers surface last.
  Per-batch and per-chunk metrics track sent/delivered/read/
  replies/stay/manual-only/program opt-outs/STOPs/blocks-reports/
  invalid numbers (console simulates delivery; delivered/read/
  invalid arrive via webhook statuses).
  - **Observation window:** after each chunk is dispatched,
    Continue stays locked for the program's window (default 24h,
    `whatsapp_trial_observation_hours`; **0 disables the window**)
    so replies/opt-outs can surface. Sending early requires
    explicit acknowledgement plus a reason
    (`{override_observation_window: true, override_reason}`),
    audit-logged with who/when/reason; either alone stays locked
    (`409 observation_window_locked` /
    `observation_override_requires_acknowledgement_and_reason`).
  - **Per-chunk warning (clean-up gate):** each chunk is judged on
    its own metrics — cumulative totals never dilute or clear a
    bad chunk's warning, which stays on the batch and must be
    re-acknowledged on every later Continue. Defaults per chunk
    of 10: **any** block/report signal
    (`whatsapp_trial_block_report_threshold_count`, default 1),
    **2+** program opt-outs/STOPs
    (`whatsapp_trial_opt_out_threshold_count`, default 2), or
    **3+** invalid numbers
    (`whatsapp_trial_invalid_threshold_count`, default 3) — a
    count threshold of 0 disables that trigger. The earlier
    percent trigger is **kept for compatibility as an additional
    per-chunk trigger** (program opt-out/STOP rate strictly above
    `whatsapp_trial_opt_out_threshold_percent`, default 25%), so
    either gate can warn. A warning pauses further chunks until
    the supervisor reviews/cleans the list; continuing requires
    `{confirm: true}`, audit-logged (who acknowledged/continued) —
    clean the list or the WhatsApp account might get blocked.
    When both gates apply, both `confirm` and the observation
    override are required. Gate settings are snapshotted onto the
    batch at creation, so channel-config edits apply to new
    batches, never retroactively to an in-flight one.
  Supervisor API: `GET programs/<slug>/whatsapp-send-batches/`
  (cumulative + per-chunk metrics, `warning_reasons` per chunk,
  `observation_unlock_at`, `observation_locked`/`continue_locked`),
  `POST .../<id>/continue/` (gates above), `.../pause/`,
  `.../cleanup/` (`{family_ids, action: remove|mark}`; remove
  inactivates membership + cancels queued welcomes). The welcome
  counts as the introduction: the first shift message does not
  repeat it.
- **Auto-scheduling off by default** (Kamal, Dec 22 2026): every
  volunteer starts with auto-scheduling off. There is no main
  shelter (Dec 28 2026): selecting a nearby shelter maps the
  family to it plus every active shelter within a direct
  10-mile radius, and a new shelter auto-attaches families
  serving nearby shelters. An organizer (whatsapp-opt-in `auto`,
  basis recorded) or the family itself (`POST
  programs/<slug>/me/auto-scheduling/` `{enabled: true}`)
  explicitly enables it, with at least one mapped shelter;
  only then are Signups offered automatically, earliest open
  Signup across all mapped shelters. The family can turn it
  off any time. No organizer approval (Dec 25 2026): with no
  mapped shelter yet the family picks a nearby shelter in the
  same flow (`nearby_shelter_id`). Leaving a shelter is
  per-shelter and sticky. Blocked families get no offers and
  cannot sign up. Signup, login,
  shelter joining, YES and START never enable it.
- **Two-level opt-out.** (1) **Auto-scheduling opt-out**
  (MANUAL / manual-only, and the default off state): no
  auto-scheduling/offer messages and scheduling ranking flags them
  never-auto-offered, but they remain in the program, can manually
  pick shifts via link/app, and still get confirmations/reminders
  for shifts they chose. (2) **Program opt-out** (LEAVE):
  membership removed/inactive, no program messages at all.
  **STOP** is program opt-out plus a phone-level suppression
  (honoured even with no matching record, survives later uploads).
  YES clears a MANUAL opt-out (auto-scheduling still needs an
  explicit organizer or family turn-on) but never overrides STOP.
  Rejoin/reactivation: **START** reply (confirmed, membership
  active, MANUAL cleared, fresh welcome), supervisor
  re-add with attestation after LEAVE (never after STOP), or the
  user joining the program again. A supervisor recording an
  attested/confirmed opt-in (`POST
  programs/<slug>/members/<family_id>/whatsapp-opt-in/`, also
  `manual_only`/`auto`) must supply a basis and is audit-logged;
  overriding a STOP opt-out is `409`.
- **Inbound keywords** are handled now, ahead of the full Yes/No
  offer webhook: `handle_inbound_keyword(phone, text, program)` plus
  `POST /api/v1/webhooks/whatsapp/` (GET handshake; POST signature
  verified with the program's app secret, else env; refused outside
  DEBUG with no secret). Routing is by the receiving number's
  phone-number ID. Delivery/read/failed statuses in the same
  webhook update batch metrics.
- **Duplicate-phone merge review.** A CSV row whose phone is
  already in this program, in another family, or repeated in the
  file queues a `DuplicatePhoneReview` instead of creating/merging/
  silently skipping. Supervisor list/resolve:
  `GET programs/<slug>/duplicate-reviews/`, `POST
  .../<id>/resolve/` with `merge_into_existing` (membership +
  shelter mapping + attestation applied to the existing family;
  memberships/history preserved, nothing deleted),
  `create_separate`, or `discard` — audit-logged on the row.
- **Privacy opt-outs.** Phone visible to Signup team and organizers and tagging allowed by default; `hide_phone` / `no_tagging` opt-outs (both OFF) are honored. No DOB, birthday, or standing photo setting.
- **Claim review.** Every claim writes a `VolunteerClaimEvent`
  (name-mismatch vs signup `name`, sensitive-history flag) visible
  to supervisors (`GET programs/<slug>/claim-events/`), who are
  also notified (WhatsApp log, no history contents). OTP remains
  the primary proof, so normal claims proceed untouched; a
  supervisor can `flag`, `clear`, or `revoke_link` pending review
  (login unlinked, history stays with the family). An earlier
  opt-out stands through claiming unless signup carries explicit
  `whatsapp_opt_in_consent`.
- **Minors** never receive WhatsApp directly: shift/welcome
  messages route to the adult primary/parent contact, and block
  (logged) when no adult has a phone.

## Invite engine (Phase 2)

One invite engine, three triggers: manual signup, organizer invite,
and shelter-driven daily auto. Organizers invite multiple families
to a Signup from its manage screen (stale-first suggestions: never
served first, then days since last Signup) and see every invited
family's status there: pending, accepted with role, declined,
cancelled/expired. Families who declined/skipped/expired for a
Signup are never suggested or invited again for it. Organizer
invites may go beyond 3 pending (the app warns).

Daily auto (`run_auto_scheduling` cron): expire day-3 invites
(organizers notified in-app/push), send day-1 and day-2 reminders,
then top every future no-host Signup up to 3 pending invites from
auto-ON families, stale-first, one pending auto invite per family.
Eligibility excludes blocked, shelter-ineligible, same-date
accepted, team members and terminal invites. WhatsApp opt-out
skips only WhatsApp; push/Home/inbox still carry the invite.

There are no gap/cap/wait/cadence knobs and no decline cooldown or
ranking boosts. The only auto setting is the program kill switch
(Setup → Annalakshmi settings → Auto-scheduling on/off); off pauses
auto invites without changing any family's on/off state.
