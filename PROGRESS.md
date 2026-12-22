# Progress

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
