# Contributing to Annalakshmi

Thanks for helping. This project coordinates real volunteers cooking for
real shelters, and the team includes high-school contributors alongside
experienced engineers. This guide explains how we work so your first
contribution is easy — and so volunteer data stays safe.

**Together We Serve Better** applies to code reviews too.

## Before you start

1. Read [AGENTS.md](AGENTS.md) (hard rules and settled product
   decisions; AI assistants must follow it too), then the
   [README](README.md) quickstart and get the app running.
2. Skim [docs/architecture.md](docs/architecture.md) and
   [docs/privacy.md](docs/privacy.md). The privacy rules are not optional.
   Maintainers setting up access, environments, or releases: see
   [docs/collaboration.md](docs/collaboration.md).
3. Pick an issue. Issues labelled `good first issue` are sized for
   newcomers. Comment "I'd like to take this" so two people don't build
   the same thing.
4. No issue for your idea? Open one first and describe the change before
   writing lots of code. Small fixes (typos, obvious bugs) can go
   straight to a pull request.

## Safeguarding and privacy rules (read this part twice)

This app holds personal data about families, including minors. As a
contributor you must:

- **Never commit real volunteer data.** No real names paired with phone
  numbers, dates of birth, home addresses, Facebook/Instagram/WhatsApp
  IDs, photos of real families, or exports from production — in code,
  tests, seed data, screenshots, issues, or PR descriptions. Invent fake
  data (`+1 555-0100`, "Test Family") instead.
- **Never commit secrets.** No `.env` files, API tokens, WhatsApp access
  tokens, database passwords, signing keys, or Expo/Apple/Google
  credentials. `.env` is git-ignored; keep it that way. If you ever
  commit a secret by accident, tell a maintainer immediately — the fix
  is rotating the secret, not just deleting the commit.
- **Never test against production data.** Local dev and staging use seed
  data only. Do not copy a production database to your laptop.
- **Treat minors' data as extra sensitive.** Minors are never contacted
  directly, never shown in recognition posts without guardian consent,
  and their details are visible only where [docs/privacy.md](docs/privacy.md)
  says so. If a feature would expose a minor's name, photo, or contact
  details, stop and ask a maintainer before building it.
- **Follow the 3-ring privacy model.** Who sees what is decided
  (Kamal, Dec 31 2026) and written as a contract in
  [docs/privacy.md](docs/privacy.md); [AGENTS.md](AGENTS.md) hard
  rule 5 is the short form every contributor and AI assistant must
  follow. Ring 1 Volunteers (signed in, not on the Signup) see
  family/adult names, profile pictures, menu/supplies, shelter
  address + volunteer notes, consented pics, and the pending invite
  count. Ring 2 Signup team & family see attendees including
  children's names, host phone, pickup/home address, shelter
  contact + drop-off instructions, and payment handles. Ring 3
  Organizers keep named invite/decline/expiry history, consent
  state, audit, and thank-you posting. Before sign-in, only a
  nameless invite teaser. Any visibility change updates
  docs/privacy.md and the role-matrix test
  (`tests_privacy_rings.py`) in the same PR, and never widens a
  ring without maintainer approval.
- **Addresses are shared on a need-to-know basis.** A host's
  pickup/home address is Ring 2 only: the Signup team (host,
  contributors, delivery) and organizers. Browsing volunteers and
  the public invite teaser never see it. Don't add features that
  widen that.
- **When in doubt, ask.** Privacy questions are welcome in issues; nobody
  will be annoyed that you checked.

If you find a security or privacy problem, do **not** open a public issue
with details. Contact a maintainer privately (see the repo's Security
tab / CODEOWNERS) and give them time to fix it.

## Workflow

### Branches

- Branch from `main`. Keep branches short-lived and focused on one issue.
- Naming: `feat/<short-name>`, `fix/<short-name>`, `docs/<short-name>`,
  `chore/<short-name>` — e.g. `feat/waitlist-join-party`,
  `fix/otp-expiry-message`.

```bash
git checkout main
git pull
git checkout -b feat/waitlist-join-party
```

### Commits

- Small, logical commits. Each commit should leave the app working.
- Message format: a short imperative summary, then a body if the "why"
  is not obvious.

```text
Add waitlist join-party request endpoint

Volunteers with no shift in 3 months can now request to join a
cooking party instead of only waiting. Host acceptance still
gates address sharing.
```

- Reference the issue in the PR description (`Closes #42`), not
  necessarily in every commit.

### Pull requests

- One issue / one idea per PR. Small PRs get reviewed fast; giant PRs
  wait. If your change is growing, split it and say so in the PR.
- Fill in the PR template: what changed, why, how you tested it, and
  screenshots for mobile UI changes (fake data only).
- CI must be green: backend checks run when `backend/` changes, mobile
  typecheck when `mobile/` changes, so docs-only PRs stay fast. Issue #2
  Phase 1 adds the chained journey to the backend suite; making the
  checks required on every PR needs the workflow updates tracked there.
- A maintainer (or the area owner in CODEOWNERS) reviews. Expect
  comments — they are about the code, not about you. Push fixes as new
  commits; don't force-push over a review in progress unless asked.
- Address every comment, or reply explaining why not. Then request
  re-review.
- Maintainers merge (squash-merge by default) once approved and green.
  Don't merge your own PR without an approval.

### Issues

- Bug reports: what you did, what you expected, what happened, steps to
  reproduce, and your setup (OS, Docker or local, app version). Fake
  data only in screenshots/logs — scrub phone numbers and names.
- Feature requests: the volunteer/coordinator problem first, then your
  proposed solution. "As a coordinator, I need … so that …" works well.
- Labels we use: `good first issue`, `bug`, `enhancement`, `backend`,
  `mobile`, `docs`, `privacy`, `needs-decision`.

## Code style

### Backend (Python / Django)

- Python 3.12, Django + Django REST Framework.
- Format and lint with **ruff** (`ruff check .`, `ruff format .`) using
  the config in `backend/`. CI runs ruff when it is configured.
- Follow Django conventions: fat models / services, thin views;
  serializers validate input; permissions on every endpoint.
- Every model change needs a migration in the same PR
  (`python manage.py makemigrations`). CI fails if a migration is
  missing. Never edit a migration that has already merged to `main`.
- No business logic in templates/admin hacks; scheduling and fairness
  rules belong in a service layer with tests.
- Type hints on new functions where practical; docstrings for anything
  non-obvious, especially scheduling/award rules.

### Mobile (TypeScript / Expo React Native)

- TypeScript strict mode; `npm run typecheck` must pass. Avoid `any` —
  if you need it, leave a comment explaining why.
- Functional components + hooks. Keep screens thin; API calls go through
  the shared API client, not ad-hoc `fetch` in components.
- Use the brand palette (deep purple / maroon / gold / cream) from the
  theme file — no hard-coded hex values scattered in components.
- Accessibility: touch targets ≥ 44pt, labels on icon buttons, text that
  scales. Many volunteers are not power users; big, clear buttons for
  Yes / No on shift offers.
- No secrets in the app bundle. Anything in `EXPO_PUBLIC_*` is public.

### General

- Match the style of the file you are editing.
- Comments explain *why*, not *what*. Delete commented-out code.
- Docs are code: if you change behaviour, update the relevant doc in the
  same PR (API changes → `docs/api.md`, data changes →
  `docs/data-model.md`, privacy-affecting changes → `docs/privacy.md`).

## Testing expectations

Run before you push:

```bash
make check            # backend tests + mobile typecheck + compose sanity
```

- **New backend logic needs tests**, especially: OTP request/verify and
  expiry, permissions (who can see whose family/address), fair-scheduling
  offer generation, accept/decline/alternate flows, waitlist and
  party-join acceptance, award calculation (rolling 12 months, ties),
  and import de-duplication/conflicts.
- **Bug fixes need a regression test** that fails before your fix.
- Mobile: typecheck must pass; add component/unit tests for non-trivial
  logic (date handling, offer state) using the test setup in `mobile/`.
- Tests use fake data only, and must not call the real WhatsApp API —
  use the console/fake OTP and notification providers.
- If a test is flaky, say so in the PR instead of re-running until green.
- Core journey coverage (issue #2 Phase 1): the chained API journey in
  `backend/apps/core/tests_e2e_journey.py` (seed -> OTP -> instant
  confirmation -> menu -> delivery -> pics -> completed + credit,
  fictional seed, console WhatsApp), the mobile logic scripts
  (`cd mobile && npm run test:scripts`, Node 22+), and the Expo-web
  Playwright smoke (`mobile/e2e/smoke.spec.ts`) against a local seeded
  backend. Native Maestro smoke is Phase 2, before production.

## Local tooling

- `make help` lists shortcuts (`make up`, `make backend-test`,
  `make mobile-typecheck`, …).
- Optional but recommended: install pre-commit hooks so formatting and
  secret checks run before you commit.

```bash
pip install pre-commit
pre-commit install
```

See `.pre-commit-config.yaml`. Hooks are a convenience; CI is the source
of truth.

## Getting help

- Stuck on setup? Open an issue with the exact command and error
  (scrubbed of secrets) — setup bugs are real bugs.
- Unsure about a design? Comment on the issue before coding. A short
  "here's my plan" saves everyone time.
- Be kind in reviews. Assume good intent, explain your reasoning, and
  remember some contributors are students learning in public. That is a
  feature of this project, not a bug.
