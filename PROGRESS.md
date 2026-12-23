# Progress

## 2026-12-22 — Main shelter organizer-only: self-join/leave + copy

- Self-join never sets the main shelter: first join, joining
  another shelter, and rejoining (stale preferred mapping / stored
  preferred shelter cleared, never resurrected) all leave the
  organizer-set main shelter unchanged; joining the main shelter
  again is a no-op preserving the organizer mapping. Family
  profile patch can no longer set `preferred_shelter` (read-only).
- Leaving clears the main shelter only when the shelter left is
  the organizer-set main shelter (both stored forms); leaving any
  other shelter keeps it. Leave response reports
  `main_shelter_cleared` + remaining main shelter. Organizer
  removing a mapping does the same. Mapping APIs now send
  `is_main_shelter`/`is_main` (a preferred mapping is not main
  when the stored main is another shelter in the program), and
  mobile no longer treats `preferred` alone as main.
- Copy: joining a shelter no longer implies Sunday offers
  (My shelters join/leave notices and confirm, auto-scheduling
  card, Home, Profile shelters, onboarding, Join Annalakshmi);
  every spot says an organizer sets the main shelter for
  automatic offers. Stale "signup link joins that shelter" copy
  removed: signup joins no shelter.
- Joined-via wording is plain everywhere via one
  `joinedViaLabel` helper (volunteers list, volunteer detail,
  own history): signup link / added by an organizer / joined
  themselves / joined in the app; internal values (seed, import,
  migration, unknown) are not shown.
- Tests: 6 new `SelfJoinLeaveMainShelterTests`; stale
  phone-change cloud test updated to the intended 502 send-failure
  surfacing (was failing at HEAD). Mobile esbuild syntax check OK;
  typecheck not run (deps not installed, npm ci EPERM here).

## 2026-12-22 — Organizer H issues + M14/M15

- Home attention: one line per job, each deep-linking to the exact
  place (ShelterManage "asks to serve" per shelter, RecognitionQueue
  ready/waiting/approve tab, PartyDetail per party, DuplicateReviews);
  the bundled lead-organizer line is split. Blind inline thank-you
  Approve on Home removed — the line opens the Approve queue so the
  full post is read first. Lead shelter cards show a visible
  "Manage <shelter>" affordance.
- Family cleanup picker: rich identifying rows (city/area, members,
  joined, mapped shelters, service count), "Showing N of M (first
  15)" cap label, picked family pinned, missing-selection hint, and
  the merge confirm names both families with their details.
- Assign: defaults to the open job (cook filled -> delivery and
  vice versa) until the organizer picks a job; job chips name who
  holds each job or "open"; the confirm names who is replaced, what
  they keep, and that they are messaged on WhatsApp.
- Matched records: opens on Needs a check; actions are state-gated
  (normal match needs nothing, checked is done, link-off cannot be
  "cleared" back on, marked records never push Clear as primary);
  plain language throughout, screen-level success notice.
- Welcome messages: cleanup is scoped to the actual group
  (`batch_payload` now sends `items`: family id/name/status/outcome/
  cleanup flag, no phone numbers; picker falls back with a warning
  on an older API), cap label "Showing N of M (first 30)", groups
  labelled by start time/size/status/queued, completed groups
  collapsed behind a toggle, cleanup available on paused/completed
  groups too.
- Same phone number twice: garbled consent copy fixed (also on the
  upload/add-volunteer screens), three resolutions equal weight,
  success notice on the screen (survives the card leaving the
  waiting list), plain status labels.
- M14 Sundays: filter counts honour the active role + shelter
  filters (party-only cards included consistently), All shows its
  count, organizer-only empty state points at Manage instead of a
  waitlist. M15: any organizer (including `is_organizer` without a
  supervisor/coordinator role row) sees the Manage tab, Manage hub
  sections/shelters, and Sunday manage rights for their shelters.
- Tests: mobile `tsc --noEmit` clean; backend guardrails +
  home-summary 36 tests OK (new assertion: batch payload items name
  the 12 group members, no phone key).
- Local commit only, not pushed.

## 2026-12-22 — Host unlink of a linked shelter

- `POST /api/v1/shifts/<linked_id>/unlink/` (host family or organizer:
  coordinator of the linked/primary shelter, program supervisor, or
  admin) removes one linked shelter from a grouped Sunday when the
  host cannot cook that much. Service:
  `apps.shifts.services.unlink_linked_shift`.
- The unlinked Sunday returns to Needs a family (unassigned, host
  offer cancelled, separate delivery offer on it cancelled, stale
  replacement requests closed); primary, host, and other linked
  shelters are unchanged. Party total/title refresh (solo clears the
  party total); stray delivery run on the unlinked shift removed,
  primary run kept with any preset meals_delivered reduced,
  cook-delivery service records for the unlinked shelter removed,
  cook-together guest/host service meals reduced by the removed
  meals. Organizers (supervisors + linked/primary shelter
  coordinators, actor excluded) are notified on WhatsApp; an
  organizer unlink also notifies the host. Refused (409) for the
  primary/solo Sundays and once delivered/past the confirmed stage.
- Mobile: grouped Sunday card shows an "Unlink <shelter> (<meals>
  meals)" link per linked shelter for the host/organizer, with a
  confirm showing meals removed and the new total to cook.
- Tests: 5 new `HostUnlinkTests` in
  `backend/apps/core/tests_shelter_grouping.py`; full backend suite
  290 tests OK, ruff clean. Mobile typecheck not run (deps not
  installed; `npm ci` failed in this environment).
- Local commit only, not pushed.

## 2026-12-22 — Host/organizer removes the primary shelter

- Extended `POST /api/v1/shifts/<id>/unlink/`: the id may now be the
  grouped Sunday's primary, not only a linked shelter. Removing the
  primary promotes the first linked Sunday (shelter-name order) to
  primary; it inherits the cooking party, delivery run, menu, pics
  and host details (`detach_shift`), and the remaining linked
  shelters are unchanged apart from pointing at the promoted
  primary. Response adds `was_primary`, `promoted_shift_id`,
  `promoted_shelter_name`; `primary_shift_id`/`shift` are the new
  primary. Solo and already-delivered Sundays still `409`, other
  families `403`.
- The removed primary returns to Needs a family (unassigned, host
  and delivery offers cancelled, stale replacement requests closed,
  host details/menu/pics moved to the promoted Sunday). Party
  total/title refresh to the smaller total (promoted solo clears
  the party total); group run meals and cook-together service meals
  drop by the removed meals; cook-delivery credit for the removed
  shelter is removed. Organizers (supervisors + coordinators of the
  removed/primary/promoted shelters, actor excluded) are notified;
  an organizer removal also notifies the host with the new total
  and new main shelter. A distinct delivery family keeps delivering
  the remaining group and is not told it was unassigned.
- Mobile: grouped Sunday card shows "Remove <primary> (<meals>
  meals)" for the host/organizer, with a confirm naming meals
  removed, the new total, and the shelter that becomes the main
  one.
- Tests: 4 new `RemovePrimaryTests` (host removes primary of three
  with inheritance + records + list; organizer removes to solo and
  host notified; promoted-shelter coordinator; permissions +
  separate delivery family); delivered-primary refusal added to
  `HostUnlinkTests`. Full backend suite 294 tests OK, ruff clean.
  Mobile esbuild syntax check OK; typecheck not run (deps not
  installed).
- Local commit only, not pushed.

## 2026-12-22 — O11a open substitute request in Needs action

- Root causes: Sundays Needs action only showed an open
  replacement to volunteer families who could claim it, so an
  organizer who does not volunteer never saw it; a request on a
  linked shelter folded onto no card (linked shifts never list);
  and a Sunday outside the list window/first page was never
  fetched, so the client-side shelter filter could not rescue it.
  After a claim, the claiming family also dropped out of Needs
  action while waiting for confirmation.
- Backend: `ReplacementRequestSerializer` now sends
  `primary_shift_id` (the grouped Sunday card), `is_claimed_by_me`,
  `can_coordinate_shelter` (that shelter's organizer, volunteer or
  not), and `can_confirm` (exactly who the confirm/decline
  endpoints accept: requesting family or that organizer).
  `GET shifts/?view=needs_action` lifts the 14-week window and
  ranks live open/claimed replacements ahead of plain confirmed
  Sundays; the shelter filter already matches linked shelters, so
  filtering to the linked shelter keeps the primary card.
- Mobile Sundays: open request is Needs action for the requesting
  family, the organizer, and volunteer families who could take
  it; claimed is Needs action for whoever confirms it and for the
  claiming family ("You offered — waiting for confirm").
  "Confirm substitute" shows from `can_confirm`. Replacement
  Sundays missing from the list are fetched directly by primary
  id and merged (load-later offset unaffected); role and shelter
  filters keep a live request for that role/shelter visible; one
  card shows the request this viewer can act on when several are
  live. Organizer can also cancel a substitute request.
- Tests: 4 new `ReplacementNeedsActionTests` in
  `backend/apps/core/tests_replacement_needs.py` (organizer +
  requesting/other family visibility with shelter filter, beyond
  the list window, linked-shelter fold onto the primary card,
  claim then organizer Confirm substitute moves the assignment).
  Full backend suite 304 tests OK, ruff clean, mobile esbuild
  syntax check OK; typecheck not run (deps not installed).
- Local commit only, not pushed.
