# Collaborative project setup

How this repo is set up so several people (including student
contributors and AI assistants) can work on it safely, and how staging
and production stay separate on Railway.

This is a **setup checklist, not a migration plan**. Nothing here moves
production data, sends a message, or creates a secret. Steps that need
an account owner are marked **[Kamal]**; steps any maintainer with the
right access can do are **[Maintainer]**; steps every contributor
follows are **[Contributor]**.

Related docs: [../CONTRIBUTING.md](../CONTRIBUTING.md) (day-to-day
workflow), [../AGENTS.md](../AGENTS.md) (hard rules, also for AI
assistants), [railway-deployment.md](railway-deployment.md)
(step-by-step Railway creation), [configuration.md](configuration.md)
(every environment variable), [deployment.md](deployment.md)
(hosting rationale), [privacy.md](privacy.md).

## Current state (read this first)

- **Staging is live on Railway and holds real volunteer data.** Until
  a production environment exists, staging *is* the live system:
  treat its access, secrets, logs, and backups with production-level
  care. (Older text in railway-deployment.md describing staging as
  seed/demo-only is superseded by this.)
- **Production does not exist yet.** Creating it, deciding what data
  goes into it, and any data move are separate, Kamal-approved steps.
  This document only prepares the shape so that step is safe when it
  comes.
- CI exists: GitHub Actions, path-filtered (`.github/workflows/`).
  Branch protection, CODEOWNERS, and external monitoring are **not**
  confirmed set up yet; they are checklist items below.

## Target environments

One Railway project (`annalakshmi`), two environments, same service
shape, **nothing shared** between them: separate databases, Redis,
volumes/buckets, domains, and every secret value.

| | `staging` | `production` |
| --- | --- | --- |
| Purpose | Validate every merge end-to-end | Real volunteers, once Kamal approves go-live |
| Data today | Real volunteer data (see above) | Does not exist yet |
| Data after go-live | Fictional/demo only; real data removed by a Kamal-approved step | Real, backed up |
| `APP_ENVIRONMENT` | `staging` | `production` (turns on fail-loud boot validation) |
| Deploy trigger | Auto-deploy on merge to `main` | Manual deploy / release tag only, never every push |
| WhatsApp | As configured for testing; test numbers prefilled, no send to 555-01XX | Real per-program accounts; test-number list cleared unless Kamal explicitly keeps an entry |
| Media | Railway volume at `/data` (current) | S3-compatible bucket, private, versioning on |
| Who has access | Named maintainers only (real data today) | Named maintainers only, smallest possible list |

Services in **each** environment (root directory in brackets):

| Service | Source | Notes |
| --- | --- | --- |
| `backend` | GitHub repo [`backend`], Dockerfile | `backend/railway.toml`: pre-deploy migrations, `/healthz/` healthcheck |
| `web` | GitHub repo [`mobile`], `Dockerfile.web` | Expo web export; `BACKEND_URL` points at **that environment's** backend; `EXPO_PUBLIC_APP_ENVIRONMENT` matches the environment |
| `Postgres` | Railway Postgres | Own instance per environment; never a shared database with two schemas |
| `Redis` | Railway Redis | Own instance; disposable cache/rate-limit state |
| `cron-reminders` | Same repo [`backend`] | Daily `send_reminders`; no public domain |
| `cron-auto-scheduling` | Same repo [`backend`] | Daily `run_auto_scheduling`; no public domain |

Rules that keep the environments separate:

- [ ] **[Maintainer]** Cron and web services get variables only from
      their own environment (Railway reference/shared variables are
      per-environment; re-check after duplicating an environment,
      because duplication copies config but must not copy values that
      point at the other environment's services).
- [ ] **[Maintainer]** No service in staging references production
      `DATABASE_URL`/`REDIS_URL`/`BACKEND_URL`, or vice versa. Check
      the resolved values after any duplication.
- [ ] **[Kamal]** Railway **PR/preview environments**, if ever
      enabled, must not copy staging/production variables or data.
      Default: leave them off; contributors test locally and on
      staging after merge.
- [ ] **[Contributor]** Never point a local backend at the staging
      or production database, Redis, or WhatsApp account "to try it".
      Local is Docker Compose + fictional seed data +
      `WHATSAPP_PROVIDER=console`.

## Access model (least privilege)

Most contributors need **GitHub only**. Railway access means access
to real volunteer data and secrets, so it stays a short named list.

| Access | Who | Why |
| --- | --- | --- |
| GitHub: Read / Triage | New and student contributors | Issues, discussion; fork + PR |
| GitHub: Write | Trusted regular contributors | Push branches, review; still no direct push to `main` (branch protection) |
| GitHub: Admin | Kamal + one named second admin | Branch protection, collaborators, secrets, Actions settings |
| Railway workspace Admin | Kamal + one named second admin | Billing, members, environments |
| Railway project access | Named maintainers only | Deploys, variables, logs (logs can contain codes while console/staging demo mode is on) |
| Meta / WhatsApp, domain registrar, Apple/Google/EAS | Kamal + named backup, organisation-owned where possible | See deployment.md account table |

Checklist:

- [ ] **[Kamal]** At least **two admins** on GitHub and on the Railway
      workspace, always, so the project survives one person leaving.
- [ ] **[Kamal]** Require 2FA for GitHub collaborators (organisation
      setting if the repo moves to an org; otherwise ask each Write
      collaborator to confirm 2FA is on).
- [ ] **[Kamal]** Decide CODEOWNERS owners (real GitHub handles) and
      add `.github/CODEOWNERS` in a small PR. Suggested coverage:
      `backend/apps/accounts/`, `backend/apps/communications/`,
      `backend/apps/programs/` (privacy/WhatsApp), `docs/privacy.md`,
      `.github/` — one named reviewer each. Do not invent handles;
      this file does not exist yet because the owners are Kamal's
      call.
- [ ] **[Maintainer]** Quarterly access review: list GitHub
      collaborators, Railway members, Meta/domain/store admins;
      remove leavers the same day they leave. Record the date of the
      review (names and dates only, in a private ops note, not here).
- [ ] **[Maintainer]** Offboarding = remove GitHub + Railway + Meta +
      store access, then rotate any secret that person could read.
      Rotation, not trust, is the control.

## Secrets separation

Names only in git (`.env.example`, configuration.md). Values live in
exactly one place per environment: Railway variables for
staging/production, EAS secrets for mobile builds, GitHub Actions
secrets only if a workflow truly needs one (current CI needs none;
it uses test-only values in the workflow file).

- [ ] **[Maintainer]** Every secret is **generated separately per
      environment**: `DJANGO_SECRET_KEY`,
      `PROGRAM_SECRETS_ENCRYPTION_KEY`, database/Redis credentials
      (via `${{Postgres.DATABASE_URL}}` / `${{Redis.REDIS_URL}}`
      reference variables, never hand-copied), WhatsApp/Meta tokens,
      storage keys, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`,
      `WHATSAPP_APP_SECRET`. Staging values must never work in
      production.
- [ ] **[Kamal]** `PROGRAM_SECRETS_ENCRYPTION_KEY` and the production
      `DJANGO_SECRET_KEY` are backed up in a password manager Kamal
      controls, separate from Railway. Losing the encryption key
      means every program supervisor re-enters channel tokens.
- [ ] **[Maintainer]** Temporary bootstrap variables
      (`BOOTSTRAP_STAGING`, `BOOTSTRAP_ADMIN_PHONE`,
      `BOOTSTRAP_ADMIN_PASSWORD`) are unset and the service redeployed
      immediately after use, every time.
- [ ] **[Maintainer]** Test-number list (Setup settings) reviewed
      before any wider sharing and before production: anyone who
      knows a listed number can sign in as it. Staging links go to
      testers only while the staging demo-code path is on.
- [ ] **[Kamal]** Enable GitHub secret scanning + push protection
      (repo Settings → Code security) and Dependabot alerts/updates.
- [ ] **[Maintainer]** Keep a private secret **inventory**: name,
      environment, where it lives, who can rotate it, last rotated.
      Never the value. If a secret is committed or pasted anywhere,
      rotate it first, then clean up; tell Kamal the same day.
- [ ] **[Contributor]** `EXPO_PUBLIC_*` values are public (baked into
      the app). Never put a token in one, in a PR, in an issue, or in
      a screenshot.

## Database backups and restore

Backups contain personal data: encrypted, access-controlled, never
downloaded to a laptop, never attached to an issue/PR.

- [ ] **[Kamal]** Confirm the Railway plan's Postgres backup/PITR
      offering and retention for each environment; enable automated
      backups on staging **now** (it holds real data) and on
      production at creation. Record retention in the private ops
      note. Suggested floor: daily backups, at least 7 days retained,
      point-in-time recovery if the plan offers it.
- [ ] **[Kamal]** Decide and write down RPO/RTO expectations in plain
      words (e.g. "lose at most a day of signups; back up within
      half a day"). This decides whether daily backups are enough.
- [ ] **[Maintainer]** Media backup matches the database story:
      staging volume snapshots if available; production bucket
      versioning on. A database restore without its photos (or vice
      versa) is a partial restore; say so in the runbook.
- [ ] **[Maintainer]** **Restore drill before production go-live,
      then quarterly:** restore the latest backup into a throwaway
      Railway environment (never over staging), boot the backend
      against it, check `/healthz/` and one read-only screen, then
      delete the throwaway environment and its data. Record date +
      result. A backup that has never been restored is a hope, not
      a backup.
- [ ] **[Maintainer]** Before any production deploy with migrations:
      confirm the latest backup completed successfully. Migrations
      run in the pre-deploy step (`backend/railway.toml`); there is
      no hand-run migration against production without a fresh
      backup and Kamal's approval.
- [ ] **[Contributor]** No database dumps, exports, or screenshots of
      real data in git, issues, or PRs. Ever. Fictional data only.

## Branch protection and PR CI

Current CI (path-filtered, so docs-only PRs stay fast):

- `Backend CI` → job **"Django checks, lint, and tests"** (runs when
  `backend/**` or the workflow changes): checks, migration drift,
  ruff, tests against ephemeral Postgres/Redis, console WhatsApp.
- `Mobile CI` → job **"TypeScript typecheck"** (runs when
  `mobile/**` or the workflow changes).

⚠️ **Known trap:** a *required* status check that is path-filtered
never reports on PRs that don't touch its paths, and GitHub then
blocks those PRs forever as "pending". So do not simply tick both
checks as required. Pick one, in this order of preference:

1. **[Maintainer, small PR]** Make both workflows always run on PRs
   and do the path filtering *inside* the job (skip the expensive
   steps, still report success), or add one always-run summary job
   that passes when the path-filtered jobs pass or are skipped.
   Then require the checks below.
2. Interim: require PR + approval + conversation resolution only,
   and the merging maintainer verifies CI is green for the paths the
   PR touched. Workable for a small team; revisit before inviting
   many collaborators.

GitHub settings checklist (repo Settings → Branches → rule for
`main`, or a ruleset):

- [ ] **[Kamal]** Require a pull request before merging; **1 approving
      review** minimum (2 for privacy/WhatsApp/auth paths once
      CODEOWNERS exists: "Require review from Code Owners").
- [ ] **[Kamal]** Dismiss stale approvals when new commits are pushed;
      require conversation resolution before merging.
- [ ] **[Kamal]** Require status checks (per the trap above):
      "Django checks, lint, and tests" and "TypeScript typecheck",
      with branches up to date before merging if the team can keep up
      with rebasing; otherwise leave up-to-date off and rely on
      squash-merge + staging validation.
- [ ] **[Kamal]** Block force pushes and branch deletion on `main`;
      apply the rule to admins too (no silent bypass; emergencies use
      a PR with a second admin approving).
- [ ] **[Kamal]** Squash-merge as the default (disable merge commits
      if the team agrees), auto-delete head branches after merge.
- [ ] **[Kamal]** Actions settings: default workflow permissions
      read-only; require approval for workflows from forks; pin
      third-party actions by version (already the case).
- [ ] **[Contributor]** Branch from `main`
      (`feat/…`, `fix/…`, `docs/…`, `chore/…`), one issue per PR,
      fill in the PR template including the privacy check, CI green,
      maintainer approval, never merge your own PR. Detail:
      CONTRIBUTING.md.

## Collaborator instructions (first day)

**[Kamal / Maintainer]** inviting someone:

1. Agree the access level from the table above (GitHub Read/Triage
   or Write; Railway only for named maintainers).
2. Send them: repo link, CONTRIBUTING.md, AGENTS.md, and this doc.
   Say explicitly: fictional data only, no real WhatsApp sends, ask
   in the issue before building anything privacy-adjacent.
3. Point them at a `good first issue`; review their first PR for the
   privacy checklist as much as for code.

**[Contributor]** starting out:

1. Read AGENTS.md (hard rules) and CONTRIBUTING.md, then run the
   README quickstart locally (Docker path; console OTP codes print
   in `make logs`).
2. Comment on the issue you want, branch, make a small change, run
   `make check` (backend tests + mobile typecheck) before pushing.
3. Open the PR with the template filled in; screenshots use
   fictional data with realistic names (no numbers in names).
4. AI assistants follow AGENTS.md exactly like humans: branch + PR,
   fictional data, no secrets, verify before claiming done.

## Release process

Staging is continuous; production is deliberate.

**Every merge to `main`** (staging):

1. CI green → maintainer squash-merges → Railway auto-deploys
   staging (`backend`, `web`, crons pick up the new image).
2. Pre-deploy migrations run; Railway waits on `/healthz/`.
3. **[Maintainer]** Smoke-check staging after anything user-facing:
   `/healthz/` returns ok, sign-in with a test number works, the
   changed screen/flow works, cron services show a recent successful
   run. Report failures plainly in the PR/issue.

**Production release** (once production exists; Kamal approves each):

1. Pick the exact commit already validated on staging. Tag it
   `vX.Y.Z` and write short release notes (what changed for
   volunteers/organizers, migrations included, anything to watch).
2. Confirm latest production backup succeeded; note the current
   production deployment ID (the rollback target).
3. Avoid Sunday morning and the Saturday-evening reminder window
   for deploys; volunteers are cooking and delivering then.
4. Deploy the tag manually in Railway (production services do not
   auto-deploy on push). Watch `/healthz/`, logs, and one real
   sign-in flow.
5. Announce in the maintainers' channel: version, time, what to
   watch. Keep the previous deployment one click away for at least
   a day.
6. **Rollback:** redeploy the previous deployment in Railway.
   Migrations are the hard part: prefer backward-compatible
   migrations (add before remove, across two releases) so old code
   runs on the new schema. Never edit a merged migration; a bad
   migration is fixed by a new migration or, worst case, a backup
   restore with Kamal's approval.
7. **Hotfix:** branch from the production tag, smallest possible
   fix, PR + CI + approval as usual, merge to `main`, verify on
   staging, then re-tag and deploy. No direct-to-production commits.

## Monitoring and health

What exists today: Railway healthchecks on `/healthz/` (backend:
200 only when the database answers **and** migrations are applied;
no user data in the response) and `/` (web), restart-on-failure,
Railway logs/metrics, and a staging-only WhatsApp diagnostics mode
(`?debug=whatsapp`, booleans/masked data only, never secret values).

To set up (safe, no data involved):

- [ ] **[Kamal]** External uptime check (any reputable pinger) on the
      staging `/healthz/` now, production `/healthz/` at go-live,
      alerting Kamal + the second admin. Interval 1–5 minutes;
      alert after 2–3 consecutive failures to avoid noise.
- [ ] **[Kamal]** Railway spending limit + usage alerts set (see
      railway-deployment.md Step 1); review monthly.
- [ ] **[Maintainer]** Weekly 5-minute check: both cron services ran
      successfully in the last 24h, no restart loop on `backend`,
      backup completed, disk/volume and database size sane, error
      rate in logs not climbing. Log review must not copy phone
      numbers or codes into issues; mask first.
- [ ] **[Kamal]** Decide on error tracking (e.g. Sentry) for backend
      + mobile before production go-live. It is **not** installed
      today; adding it is a code PR plus per-environment DSNs, with
      PII scrubbing configured before it is enabled.
- [ ] **[Maintainer]** WhatsApp health: watch for template
      rejections / webhook failures from Meta and OTP failure
      reports from organizers; staging diagnostics above help tell
      "not configured" from "Meta-side error" without shell access.
- [ ] **[Maintainer]** Incident basics, written privately (contacts
      do not belong in this repo): who is alerted, how to pause
      WhatsApp sending (provider/config switch), how to roll back,
      how to rotate a secret, how organizers are informed. Keep the
      public version of the procedure here; keep names/numbers out.

## Setup sequence

Do these in order; each step is safe on its own and none moves data.

1. **[Kamal]** Second GitHub admin + second Railway admin named;
   2FA confirmed; secret scanning/push protection + Dependabot on.
2. **[Maintainer]** CI always-report fix (branch protection trap
   above), then **[Kamal]** branch protection on `main` per the
   checklist; CODEOWNERS PR once owners are named.
3. **[Kamal]** Staging Postgres backups enabled + retention recorded;
   uptime check on staging `/healthz/`; spending alerts confirmed.
4. **[Maintainer]** Secret inventory written (names/owners/dates
   only); bootstrap variables confirmed unset; test-number list
   reviewed.
5. **[Maintainer]** Restore drill into a throwaway environment;
   result recorded; throwaway deleted.
6. **[Kamal]** Invite collaborators at the agreed access levels with
   the first-day instructions above.
7. Later, separately approved: create production per
   railway-deployment.md Step 6 (fresh secrets, S3 media, manual
   deploys), decide data go-live, clear test numbers, then follow
   the release process above. **Not part of this checklist.**

## Open decisions for Kamal

- Second admin names (GitHub + Railway) and CODEOWNERS handles.
- Backup retention / RPO-RTO, and whether PITR is worth the plan cost.
- Error tracking choice (or explicitly none) before production.
- Uptime/alert channel (who gets paged, how).
- When production is created and what happens to staging's real data
  at that point (separate approved step; nothing here assumes it).
