# AGENTS.md — rules for AI coding assistants

This file is for AI assistants (and humans) working in this repo.
Read it before changing code. Human workflow detail is in
[CONTRIBUTING.md](CONTRIBUTING.md); product/privacy detail is in
[docs/privacy.md](docs/privacy.md) and [docs/roles.md](docs/roles.md).

## What this is

Annalakshmi by Sewa Seattle coordinates Sunday home cooking, pickup,
and delivery to homeless shelters. Families sign in with a WhatsApp
code, host a Signup or join one as a contributor, deliver meals,
upload photos, and
get a thank-you post. Organizers manage shelters, Signups, volunteers,
and the thank-you queue.

Monorepo:

- `backend/` — Django 5.1 + Django REST Framework, PostgreSQL, Redis,
  token auth, OpenAPI at `/api/schema/`. Apps: accounts, families,
  shelters, shifts, communications, recognition, imports, programs,
  core.
- `mobile/` — Expo SDK 54 / React Native 0.81 (Android targetSdk 36) / TypeScript. One
  codebase: web now, iOS/Android later. Same REST API.
- `docs/` — architecture, data model, API, configuration, deployment,
  WhatsApp setup/templates, privacy, roles, import.
- Hosting: Railway staging only so far (backend, web, Postgres, Redis,
  reminder cron). No production, no custom domain yet.
- CI: GitHub Actions, backend checks/tests and mobile typecheck,
  path-filtered (`.github/workflows/`).

## Hard rules (never break these)

1. **No real data in git.** No real names paired with phone numbers,
   dates of birth, home addresses, photos of real families, or
   production/staging exports — in code, tests, seed data, fixtures,
   screenshots, issues, or PRs. Invent fictional data only
   (`+1 555-0100` numbers, invented family names with no numbers in
   them). Staging holds real volunteer data; never copy it anywhere.
2. **No secrets in git.** No `.env`, tokens, WhatsApp access tokens,
   database passwords, signing keys. `.env.example` holds names and
   safe local defaults only. If a secret is committed, tell a
   maintainer immediately; rotation is the fix, not deletion.
3. **No real WhatsApp sends from dev or tests.** Local/test runs use
   `WHATSAPP_PROVIDER=console` (codes print in backend logs). Tests
   must mock the WhatsApp API. Never point a dev backend at the real
   WhatsApp account or staging database to "try it". Fictional
   555-01XX numbers (e.g. +1 425-555-0123) are test numbers in
   staging/local only: the sign-in code is prefilled with a clear
   test label and no WhatsApp is ever sent to them, even with the
   cloud provider configured. Production never returns a test code.
4. **WhatsApp code only.** Sign-in is a one-time code over WhatsApp.
   No passwords, no email login, no SMS fallback. Do not add them.
5. **Privacy is a feature — the 3-ring model (Kamal, Dec 31
   2026; full contract in docs/privacy.md, agents must follow
   it).** Ring 1 Volunteers (signed in, not on the Signup) see
   family/adult names, profile pictures, menu/supplies, shelter
   address + volunteer notes, consented pics, and the pending
   invite **count**. Ring 2 Signup team & family (host,
   contributors, delivery + own family adults) see attendees
   including children's names, host phone, pickup/home address,
   shelter contact + drop-off instructions, and payment
   handles; family admin (members, ZIP, mapped shelters, hours
   detail, privacy choices) stays own-family + organizers.
   Ring 3 Organizers keep named invite/decline/expiry history,
   consent state, audit, bulk, thank-you posting — routine
   coordination lives in Ring 2, do not push it back to
   organizers. Before sign-in only a nameless invite teaser
   (date, shelters, meals, open roles): no names, ever.
   Decisions recorded: host name visible while browsing (#26
   closed), profile picture visible to signed-in volunteers
   with initials-only opt-out, attendees team/organizers only,
   minor names OK in Rings 2-3, minor numbers (none stored;
   if ever) only organizers + minor's family + host family.
   Minors are never contacted, never carry a phone/account/
   picture, and never appear in posts without guardian
   consent; attendee text never auto-publishes in captions.
   Choices live in Profile > "Who can see my information"
   with Preview as Volunteer/Team/Organizer; own choice only,
   defaults favor coordination, no silent widening. Joining
   discloses the Ring 1 to Ring 2 unlock on the button.
   Joining as a contributor is instant while the host plan
   keeps contributor joins open and under any host cap
   (Kamal, Jan 1 2027, replacing unlimited); no host approval
   queue. Delivery joining likewise follows the host plan
   toggles (help needed + delivery open). Serializers enforce rings
   (null fields); `tests_privacy_rings.py` is the role-matrix
   spec — update docs/privacy.md + that test in the same PR
   as any visibility change. Do not widen any of this without
   maintainer approval.
6. **One number, one family.** A phone number belongs to exactly one
   family; any adult number in the family signs into the same family
   account. Every family has at least one number. Members without
   numbers are fine. Never silently merge families.
7. **Branch + PR, never push to `main`. Small PRs only.** One
   issue / one idea per PR, CI green, maintainer approval before
   merge. Do not merge your own PR. If a change touches several
   issues, split it into a sequence of small PRs off current
   `main`, each independently reviewable, testable, and
   revertible; land and verify them one at a time. Never bundle
   unrelated fixes, features, migrations, and copy into one large
   PR: PR #214 (62 files, validation + age + estimates + alerts +
   invite install + name confirmation) went stale against four
   merged PRs, could not be reviewed or merged whole, and had to
   be split and partly dropped (Kamal, Dec 31 2026). A PR a
   reviewer cannot hold in their head is too big: split it before
   asking for review, and rebase onto current `main` instead of
   letting it drift.
8. **Verify before claiming; close issues only after merge +
   staging verification.** "Done" means: tests/typecheck ran and
   passed, and for deployed changes the live staging behaviour was
   checked. Report failures plainly with the actual error. An
   issue is done only when its fix has merged to `main`, staging
   has deployed it, and the live behaviour was verified (health
   check plus the actual flow/endpoint). Never close an issue
   because a PR is open, checks are green, or the code looks
   right: issues #26, #68, #74-#76, #85, #86, and #145 were
   closed while PR #214 was still unmerged, which hid unfinished
   work (Kamal, Dec 31 2026). Use "Part of #N" in PR text, not a
   closing keyword, unless merge + staging verification will
   truly complete the issue; then close it with a comment citing
   the merged PR and the staging evidence. If you find an issue
   closed without that evidence, reopen it or record the missing
   verification instead of treating it as done.

## Product decisions already made (do not re-litigate in code)

- **Roles are two levels:** Organizer and Volunteer. Exactly five
  organizers today; everyone else is a volunteer. Organizer access
  changes in exactly one place: organizer Manage > Setup >
  Program settings, by number. No promote/demote anywhere else, and no
  volunteer-facing "become an organizer" flow or copy. That page
  also holds blocked numbers: a blocked number (and its family)
  cannot host, join, or deliver a signup and is never
  auto-scheduled; sign-in/history still work. Organizers can
  switch Profile between organizer and volunteer view (persisted
  per number) to experience the simple volunteer view.
- **Signup is minimal:** branding, phone number, Go. No sign-in vs
  sign-up choice, no shelter pick at signup. Role/family status
  decides the home screen after the code.
- **No Facebook/Instagram ID collection.** Thank-you posts are
  copy-pasted by an organizer; do not re-add social ID fields.
- **Grouped Signups:** confirming a host bundles nearby shelters
  (within 10 miles) into one grouped Signup / one pickup. One Signup
  is primary, others link to it. Host/organizer can unlink a shelter;
  removing the primary promotes a linked shelter. No meal cap.
- **"Invite me to serve" naming (Kamal, Dec 31 2026):**
  user-facing name for automatic volunteer invitations; status
  "Volunteer invitations on/off", button "Turn on invitations".
  Copy must say invitation only, nothing assigned until accept,
  only a few families invited at a time to avoid spam, reminder
  before inviting the next family, decline/another date. No
  separate new-Signup alert toggle (#85 closed as covered by
  Home next 3, Signups, contributor joining, and these
  invitations). Persistent Home and Signups card whenever
  invitations are off; permanent toggle also in
  Profile/Family details.
  Internal API/model names stay `auto_scheduling`.
- **Auto-scheduling is OFF by default** for every volunteer. The
  family turns it on/off itself, picking a nearby shelter in the
  same flow (mapped to it plus direct 10-mile neighbors; there is
  no main/primary shelter, Dec 28 2026); no organizer approval
  (Dec 25 2026). New shelters auto-attach families serving
  nearby shelters; per-shelter leaves stick. An organizer
  can also set it; blocked families get no invites and cannot
  sign up. Invite engine Phase 2: daily auto tops future Signups with
  host or delivery open up to 3 pending invites (Any /
  Host-intent / Delivery-intent), stale-first, one pending auto
  per family, reminders day 1/day 2, expiry day 3 + organizer
  notify, never re-invite terminal family+Signup. Past unfilled
  Signups get a 7-day grace week (organizer Record service /
  Assign; volunteers no longer see needing help), then the daily
  cron auto-cancels the group (`no_host_found` /
  `no_delivery_found`, pending expires silently, no credit, one
  batched organizer summary); recorded service/pics/delivery/
  credit/waiting/ready/completed never auto-cancels. Invite
  history is an organizer-only chronological timeline on Signup
  details + family details (own family sees its own), retained
  on cancelled Signups. No
  gap/cap/cooldown/ranking boosts; only the program kill switch.
  Signup, login, and joining a shelter never enable it.
- **Complete Signup / auto-close (Kamal, Dec 30 2026; pics
  Jan 1 2027):** one sheet, host OKs delivery + pics +
  volunteers inline. Pics never block: consented pics ->
  Ready for post (organizer thank-you queue); no pics ->
  Completed with no queue and no pics chase. Defaults: menu
  outside app, supplies closed host-provided, no delivery =
  host delivered, pending invites cancelled, money never
  touched. The day after service a host-served Signup
  auto-closes itself (no host tap required; a still-open
  substitute search closes with it), labelled as an app
  action; no-host Signups auto-cancel labelled
  "Auto-cancelled by app". Credit/hours recorded once
  (idempotent). Organizer can undo an auto-close before
  posting.
- **Host plan (Kamal, Jan 1 2027):** host/organizer edits
  cooking location (home/other), pickup time/place/note (Ring
  2), delivery help needed, delivery/contributor open-close
  toggles, contributor cap (enforced on instant join, invite
  and link redeem; never below current contributors),
  Signup-only payment handles vs family default (explicit
  scope, never a silent profile edit), and handed-over.
  Material changes notify the team; closing a role notifies
  organizers. Shelters/meals shown are the grouped Signup's.
- **Host team invites (Kamal, Jan 1 2027):** host/organizer
  invite named families as contributor/delivery via
  `team-invites/`, respecting host-plan open/cap, pending host
  invites capped at 10, never blocked/STOP-unreachable or test
  families unless debug ON, declines stay Ring 3 (host sees
  pending count only). Invite is for that one role; nobody is
  auto-added anywhere. When a pending invitee accepts as host,
  other pending invitees are notified they may choose a
  remaining open role or decline, not auto-added as
  contributors. Assign/unassign others stays organizer-only.
- **Message your team (Kamal, Jan 1 2027, Simplify):** free
  text from any team member or organizer, Messages list + push,
  500 chars, 10/day/family/Signup, Ring 2 only, never Feed or
  WhatsApp free text. Activity summaries content-free.
- **Wrap up / organizer edits (Kamal, Jan 1 2027, Simplify):**
  host thank-you preview + flag-a-pic (organizer posts). No
  change requests: host messages organizers outside the app,
  organizer edits date/meals/shelters/cancel/people directly
  in the Signup rows (soft-cancel keeps history). Host removes
  contributor/delivery directly with notify; organizer anyone.
- **Simplify Signup (Kamal, Jan 1 2027 v2-v4):** one standard
  detail page, 7 rows (people/shelters/menu+supplies/cooking/
  delivery/pics/wrap-up); only host + shelter are required, an
  unset optional area is green with the assumption stated
  (host delivering, arranging outside the app, no pics is the
  host's choice), yellow/red only for missing host or an
  unfinished opt-in, pics never block. Server `row_status`
  per area (`ok`/`attention`/`blocking`/`not_yet` + summary)
  is the one vocabulary. Menu is one host-typed text box
  (`menu_text`, Ring 1, blank = outside the app; catalog stays
  for history/imports, not the Signup flow); supply lines are
  editable anytime except a cancelled Signup. Follow-up PRs
  delete the workspace/host-plan/wrap-up cards, preset
  Message team, and change requests; do not re-add them.
- **Menu/supplies/payment (Phase 3):** host sets `menu_mode`
  unset/in_app/outside_app; no auto-default menu until in_app.
  Team families claim supplies first-come with partial
  quantities, release/brought. Host Zelle/Venmo/PayPal handles
  are serializer-gated to the Signup team + organizers only;
  others get a contribute CTA without handles. Never put
  handles in share cards, WhatsApp, captions, or public APIs.
- **Generic invite link (Phase 4):** organizer share link per
  Signup, role intent any/host/contributor/delivery, defaults
  7-day expiry (or Signup date) and 10 uses, hashed token,
  revoke/rotate, redemption audit. Public landing is a
  nameless teaser (3-ring privacy, Dec 31 2026): date,
  shelters, total meals, open roles only — never names,
  address, phone, or payment. Redeem joins the team via
  instant confirmation (source=link); a non-member family
  joins the program on redeem; blocked refused; filled role
  offers contributor/alternate, never a waitlist.
- **Terminology is Signups** (Kamal, Dec 24 2026): people host a
  signup, join an existing signup, or sign up to deliver. Do not
  call the entity a "Sunday" in UI/messages/docs; Sunday remains
  the weekday/date word and in approved WhatsApp template bodies.
  API/model names keep their historical names. **There is no
  waitlist** (removed Dec 24 2026): historical rows are kept, old
  waitlist endpoints return 410, do not re-add waitlist UI.
- **Signup lifecycle:** Needs a family → Confirmed → Waiting for
  pics → Ready for post → Completed.
- **No asks to serve / no host approval** (Kamal, Dec 28 2026):
  signing up for an open role confirms instantly; joining a
  hosted Signup as a contributor is instant while the host
  plan keeps joins open and under any host cap (Kamal, Jan 1
  2027; cook-together folded into contributor; blocked/past/
  filled host-delivery guards stay). Old
  application list/approve/reject/withdraw, party, and host join
  accept/decline/withdraw endpoints return 410 (parties list
  returns []). Legacy accepted guests converted to contributors
  by migration 0022; pending asks close. Legacy pending
  applications are resolved only by the one-time
  `cleanup_legacy_asks` command (dry-run default, `--apply`
  confirms earliest waiting family per future open role and
  closes pending party joins). Family-join approval, substitute
  confirmation, and invite accept/skip are separate flows and
  stay.
- **Five starting shelters**, add-a-shelter flow in-app. Do not
  hard-code a sixth.
- **WhatsApp consent is not organizer UX.** Sign-in with a WhatsApp
  code (or not opting out after the welcome message) is the opt-in;
  families toggle WhatsApp messages in their own profile. STOP /
  LEAVE / profile-off are never overridden.
- **UX style:** minimal, plain words, one clear action per screen,
  large tap targets, no internal jargon shown to volunteers, no
  descriptive clutter. Brand: Annalakshmi by Sewa Seattle; deep
  purple, maroon, gold, cream. Use theme colours, no hard-coded hex
  scattered in components.

## Setup and verification commands

Docker (recommended):

```bash
cp .env.example .env     # local defaults work as-is
make up                  # Postgres, Redis, backend
make migrate
make seed                # fictional demo data only
make backend-test        # backend tests in the container
make logs                # OTP codes print here in console mode
make down
```

Mobile (needs Node 20+):

```bash
cd mobile
npm install
npx expo start           # or: npm run web
npm run typecheck        # must pass
```

Backend without Docker (Python 3.12+; SQLite works for tests):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Before asking for review, run what CI runs:

```bash
cd backend && python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test
ruff check backend        # if ruff is available
cd mobile && npm run typecheck
```

`make check` wraps backend tests + mobile typecheck + compose sanity.

## How to work here

- **Migrations:** every model change ships its migration in the same
  PR. Never edit a migration already merged to `main`.
- **Tests:** new backend logic needs tests, especially permissions
  (who sees whose family/address), OTP, scheduling/offers,
  accept/decline, contributor join, awards, imports. Bug fixes need a
  regression test that fails before the fix. Fictional data only.
- **API changes** update `docs/api.md`; data changes update
  `docs/data-model.md`; privacy-affecting changes update
  `docs/privacy.md`. Docs are part of the change, not a follow-up.
- **Config, not code:** host, domain, WhatsApp account, storage, and
  store identity are environment variables (see
  `docs/configuration.md` and `.env.example`). Add new choices there,
  with safe local defaults, instead of hard-coding.
- **Match the file you edit.** Fat models/services, thin views,
  serializers validate, permissions on every endpoint. Mobile:
  functional components + hooks, API calls through the shared client,
  TypeScript strict, avoid `any` (comment why if unavoidable).
- **Screenshots** for UI changes use fictional data and realistic
  names (no numbers in names, no "demo/test" wording).
- **Stuck or unsure about privacy/product scope?** Ask in the issue
  before building. A short plan comment beats a wrong PR.
- **Known next work** (check issues first): core organizer testing
  fixes, name cleanup for number-only volunteers, production
  hardening, app stores last.

- **One Signup destination (Kamal, Jan 1 2027):** every Signup
  listing (Home, Feed, Signups, available/open, service history,
  shelter history/Signups, notifications) opens the Signup
  detail via `openSignup(navigation, shiftId, section?)`; an
  action tap inside a listing (host/menu/shelter/delivery/pics/
  thank-you/complete/invite) opens detail + that section so the
  action page sits on top and Back/Complete returns to the
  detail, never the listing. No screen outside the detail/action
  screens navigates directly to SignupDetail/MenuSupplies/
  PhotoUpload/CompleteSignup/ThankYouPostEditor/ShiftManage
  (CI guard `mobile/scripts/test-signup-navigation.mjs`).
  In-app/push/inbox links naming a Signup land on detail; naming
  an action they carry its section (aliases normalize backend +
  mobile). WhatsApp templates cannot carry a per-Signup URL
  today (static URL button only); the mirrored inbox/push row
  carries the exact link — see docs/whatsapp-templates.md.

- **Host priority (Kamal, Jan 2, 2027):** an open Signup with no host, or a live substitute search, shows only one join CTA: Join as Host for this Signup. No contributor/delivery join CTAs (card, invite link, apply, accept) until a host is set; the host then opens other roles. Auto-invite is host first; delivery auto-invites only after a host is mapped/set, and none while a substitute search is live.
