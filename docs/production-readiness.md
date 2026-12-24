# Production readiness

Status Dec 23, 2026: staging live with real data; production not
created. No data migration, live send, or test-organizer removal is
authorized by this checklist. Kamal approves each go-live step.

## Code gates now enforced

Production refuses to boot unless: debug off, long secret key, https
public/signup URLs, explicit allowed hosts (no `*`), Postgres,
WhatsApp cloud/program provider with templates, webhook verify token,
WhatsApp app secret, WABA ID, program-secrets encryption key, S3 media
with bucket/keys, and production-only CORS origins. Staging WhatsApp
deep diagnostics (`/healthz/?debug=whatsapp`) require staff auth.
Test organizer creation refuses production; simulation links are dead
in production; production test codes only for explicitly listed test
numbers (clear the list before go-live unless Kamal keeps an entry).

## Railway production shape

Create a separate `production` environment in the same project, never
by copying staging values: `backend`, `web`, own Postgres, own Redis,
`cron-reminders`, `cron-auto-scheduling`. Manual deploy/release tag
only; no auto-deploy on push. Web `BACKEND_URL` points only to
production backend. Crons have no public domain. Railway subdomain is
acceptable at first; custom domain later requires updating public
URLs, CSRF/CORS, Meta webhook/privacy/terms URLs, and signup links.

Generate fresh per environment: `DJANGO_SECRET_KEY`,
`PROGRAM_SECRETS_ENCRYPTION_KEY`, webhook verify token, storage keys.
Database/Redis via reference variables. WhatsApp token: regenerate
after Meta Advanced Access approval, store only in Railway, verify
granular WABA access, then test Kamal, then Radha, before any batch.
Back up encryption key + secret key in Kamal's password manager.

## Backups, media, monitoring

- Enable Postgres automated backups/PITR if plan allows; floor daily,
  7+ days. Record retention/RPO/RTO privately.
- Production media: private S3-compatible bucket, versioning on,
  least-privilege keys, lifecycle/backup matching database story.
- Restore drill into throwaway environment before go-live, quarterly
  after; verify `/healthz/` and one read-only screen; delete throwaway.
- External uptime check on staging now, production at go-live;
  alert Kamal + second admin after 2-3 failures.
- Railway spending limit/alerts; weekly cron/backup/restart/log check.
- Decide Sentry/error tracking with PII scrubbing, or explicitly none.

## Release checklist

1. Exact commit validated on staging; tag `vX.Y.Z`; release notes.
2. Latest production backup verified; note rollback deployment ID.
3. Avoid Sunday morning / Saturday reminder window.
4. Deploy tag manually; watch health, logs, one real sign-in.
5. Announce version/time/watch items to maintainers.
6. Rollback = redeploy previous deployment. Prefer backward-compatible
   migrations across two releases; never edit merged migrations.

## Exact Kamal-only steps

1. Name second GitHub + Railway admin; confirm collaborator 2FA.
2. Approve creating Railway production environment and its cost.
3. Approve S3 bucket/provider and backup retention/RPO/RTO.
4. Store production secret/encryption keys in password manager.
5. After Meta Advanced Access: approve token regeneration/rotation.
6. Decide data go-live method and timing; approve any migration.
7. Approve clearing production test-number list / test organizer.
8. Approve first production deploy and first WhatsApp batch (trial 10,
   24h opt-out check) separately.
9. Choose uptime/error-tracking provider and alert recipients.
10. Later: custom domain, app-store accounts, push notifications.
