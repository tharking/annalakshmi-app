# Configuration: every choice stays open

**Principle:** deployment host, domain, and app-store accounts are
*environment configuration*, never code. WhatsApp account, Facebook
Page, and Instagram account are **per-program configuration**: each
Program Supervisor enters their program's own accounts in the app
(encrypted in the database), with the environment values below kept
as the deployment-wide fallback. Choosing or changing any of these
never means editing the codebase. This page is the single matrix.

Local development needs none of this: defaults run with console
WhatsApp, SQLite/local Postgres, local photo storage, social posting
off, and the current app identity.

## The choices

| Choice to make later | Controlled by | Where set | If unset |
| --- | --- | --- | --- |
| Deployment host (Render/Railway/Fly/VPS/…) | Nothing in code — any host that runs the `backend/` Docker image + Postgres + env vars | Host dashboard | App simply isn't deployed; local/CI unaffected |
| Environment name | `APP_ENVIRONMENT` = `local`/`staging`/`production` | Host env | `local`: safe dev defaults, no production validation |
| Backend domain | `PUBLIC_BASE_URL`, `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS` | Host env | `http://localhost:8000`; production boot refuses placeholder domains |
| Signup / deep-link domain | `PUBLIC_SIGNUP_URL` (defaults to `PUBLIC_BASE_URL` + `/signup`) | Host env | Derived from `PUBLIC_BASE_URL` |
| Invite-link domain | `PUBLIC_INVITE_URL` (defaults to `PUBLIC_BASE_URL` + `/invite`; point at the web origin serving `/invite/<token>` when it differs from the API origin) | Host env | Derived from `PUBLIC_BASE_URL` |
| Database | `DATABASE_URL` (or `PG*` vars) | Host secret manager | SQLite locally; production boot refuses without Postgres |
| Photo storage | `MEDIA_STORAGE_BACKEND` = `local`/`s3`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME`, `AWS_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_S3_CUSTOM_DOMAIN` | Host secret manager | Local disk; `s3` works with AWS/R2/B2/MinIO via endpoint URL |
| WhatsApp account & number (per program) | Program Supervisor in-app: Profile → WhatsApp/Facebook/Instagram settings (enabled, phone-number ID, WABA ID, display number, templates; tokens encrypted in DB, write-only). Env fallback: `WHATSAPP_PROVIDER` = `console`/`cloud`/`program`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANGUAGE` | In-app (per program) / host secret manager (fallback) | Program config wins when enabled; otherwise the env account (`cloud` only); `console` logs only, must be set explicitly, is honoured only in local/staging, and production boot refuses it. `WHATSAPP_PROVIDER=program` = accounts live in DB only: a send with no program context (normal sign-in) and no connected program fails loudly (`502`, no code issued) instead of silently logging to console |
| Program channel secret encryption | `PROGRAM_SECRETS_ENCRYPTION_KEY` (Fernet key, generate once per deployment) | Host secret manager | Dev fallback derived from `DJANGO_SECRET_KEY`; set explicitly in production and back it up — losing it means supervisors re-enter tokens |
| Default program (legacy links) | `DEFAULT_PROGRAM_SLUG` | Host env | `sewa-annalakshmi`; shelter-only signup links resolve here |
| WhatsApp template names | `WHATSAPP_OTP_TEMPLATE`, `WHATSAPP_OFFER_TEMPLATE`, `WHATSAPP_CONFIRMED_TEMPLATE`, `WHATSAPP_REMINDER_1MONTH_TEMPLATE`, `WHATSAPP_REMINDER_1WEEK_TEMPLATE`, `WHATSAPP_RECOGNITION_TEMPLATE`, `WHATSAPP_FAMILY_INVITE_TEMPLATE`, `WHATSAPP_FAMILY_JOIN_REQUEST_TEMPLATE`, `WHATSAPP_INTRO_TEMPLATE`, `WHATSAPP_SERVICE_COMPLETED_TEMPLATE`, `WHATSAPP_REPLACEMENT_TEMPLATE`, `WHATSAPP_PARTY_JOIN_TEMPLATE`, plus config-gated `WHATSAPP_SIGNUP_INVITE_TEMPLATE`, `WHATSAPP_SIGNUP_UPDATE_TEMPLATE`, `WHATSAPP_ORGANIZER_ALERT_TEMPLATE`, `WHATSAPP_ACCOUNT_UPDATE_TEMPLATE`, `WHATSAPP_FAMILY_JOIN_DECISION_TEMPLATE`, `WHATSAPP_SIGNUP_PICS_NEEDED_TEMPLATE` | Host env / per-program | Approved names by default; config-gated names stay blank until Meta approves that template (blank = inbox+push only; see whatsapp-templates.md) |
| Facebook Page for posting (per program) | Supervisor in-app: page ID/handle, enable switch, dry-run/live, token (encrypted). Env fallback: `SOCIAL_POSTING_ENABLED`, `FACEBOOK_POSTING_ENABLED`, `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_ACCESS_TOKEN`, `SOCIAL_POSTING_MODE`, `META_GRAPH_API_VERSION` | In-app (per program) / host secret manager (fallback) | Posting off; recognition posts stay drafts for manual posting |
| Instagram account for posting (per program) | Supervisor in-app: account ID/handle, enable switch, dry-run/live, token (encrypted). Env fallback: `SOCIAL_POSTING_ENABLED`, `INSTAGRAM_POSTING_ENABLED`, `INSTAGRAM_BUSINESS_ACCOUNT_ID`, `INSTAGRAM_ACCESS_TOKEN`, `SOCIAL_POSTING_MODE` | In-app (per program) / host secret manager (fallback) | Posting off; drafts only. Instagram also needs a photo per post |
| One-tap Meta connect (supervisor connects WhatsApp / FB Page / IG from Channel Settings) | `META_APP_ID`, `META_APP_SECRET` (falls back to `WHATSAPP_APP_SECRET`), `META_EMBEDDED_SIGNUP_CONFIG_ID`, `META_FACEBOOK_LOGIN_CONFIG_ID`, `META_CONNECT_REDIRECT_URI` (default `PUBLIC_BASE_URL` + `/api/v1/meta/connect/callback/`), `META_CONNECT_APP_RETURN_URL` (default `annalakshmi://meta-connect`), optional `META_WHATSAPP_REGISTER_PIN`. See [meta-connect.md](meta-connect.md) | Host secret manager (app ID/config IDs are not secret, the app secret is); redirect URI + app domains also registered in the Meta console | Connect unavailable: start returns `503 meta_connect_not_configured`, app shows the manual-fallback note; manual token paste and everything else keep working. Connecting never enables a channel or live posting (dry-run/triple-safety unchanged) |
| Mobile API domain | `EXPO_PUBLIC_API_BASE_URL` | Local `.env`; **EAS environment variables** per profile (preview/production) | `http://localhost:8000/api/v1` (dev only) |
| App name / slug / scheme / version | `EXPO_PUBLIC_APP_NAME`, `EXPO_SLUG`, `EXPO_SCHEME`, `EXPO_PUBLIC_APP_VERSION` | Local `.env` / EAS env | `Annalakshmi` / `annalakshmi` / `annalakshmi` / `0.1.0` |
| iOS bundle ID (Apple account) | `IOS_BUNDLE_IDENTIFIER` | EAS env | `org.sewaseattle.annalakshmi` |
| Android package (Play account) | `ANDROID_PACKAGE` | EAS env | `org.sewaseattle.annalakshmi` |
| Expo/EAS owner + project | `EXPO_OWNER`, `EAS_PROJECT_ID` | EAS env / local `.env` | Unlinked; `eas init` under the chosen account supplies both |
| Expo push access token | `EXPO_ACCESS_TOKEN` (backend only, never `EXPO_PUBLIC_*`) | Host secret manager | Unset: push sends without an Authorization header. Set it when the Expo project enforces push security; send + receipt calls then carry it as a Bearer header. Push receipts are fetched by the `fetch_push_receipts` management command — run it on cron every 15–30 minutes alongside reminders |
| Django secret / debug | `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` | Host secret manager | Dev placeholder locally; production boot refuses placeholders and `DEBUG=true` |

App-store *accounts* themselves (Apple Developer, Google Play Console)
live outside the repo: EAS Submit uses whichever accounts are linked
at submit time. The only repo-side identity is bundle ID/package above
— decide those before first store submission, because stores treat
them as permanent per listing.

## Where values live, per environment

| Environment | Backend values | Mobile values |
| --- | --- | --- |
| Local | Root `.env` (copy `.env.example`) or shell env | `mobile/.env` |
| CI (GitHub Actions) | Workflow `env:` in `.github/workflows/backend-ci.yml` — console WhatsApp, test-only secret, never real credentials | No secrets; typecheck only |
| Staging | Host secret manager, staging accounts/number/pages | EAS `preview` environment variables |
| Production | Host secret manager, production accounts; `APP_ENVIRONMENT=production` | EAS `production` environment variables |

Secrets (tokens, keys, `DJANGO_SECRET_KEY`) only ever live in secret
managers / EAS secrets — never in git, never in `EXPO_PUBLIC_*`
(those are bundled into the app and public).

## Staging sign-in code (temporary, until WhatsApp connects)

With `APP_ENVIRONMENT=staging` only, the OTP request response
includes `staging_demo_code` for any phone number, and staging
builds (`EXPO_PUBLIC_APP_ENVIRONMENT=staging`) show and prefill
it, labelled "Staging only — code shown because WhatsApp is not
connected yet". Anyone with the staging link can sign in as any
number, so staging links go to testers only, never publicly.
Production and local (non-DEBUG) never return a code (tested);
local DEBUG `dev_code` is unchanged. Remove this path once the
WhatsApp sender is connected.

## Production safety validation

With `APP_ENVIRONMENT=production` the backend refuses to boot and
lists every problem when: debug is on, the secret key is a
placeholder/short, `PUBLIC_BASE_URL`/`PUBLIC_SIGNUP_URL` are not real
https URLs, the domain is missing from `DJANGO_ALLOWED_HOSTS`, no
Postgres is configured, WhatsApp is still `console` (or `cloud`
without token/number/templates; `program` mode needs no env account
because each program's supervisor configures its own in-app), S3
storage is selected without bucket/keys, or live env social posting
is enabled without that channel's ID/token.

## Social posting safety

Recognition posts are drafts by default. Per program, live posting
requires the channel enabled in the supervisor's channel settings,
posting mode set to live there, and that program's page/account ID +
token. The env fallback keeps the same triple safety
(`SOCIAL_POSTING_ENABLED`, channel switch, `SOCIAL_POSTING_MODE=live`).
Enabled-but-dry-run only logs what would post, in both paths. Tagging is allowed by default for adult members unless they turned
on the `no_tagging` opt-out, which organizers must honor; posts
never contain phone numbers, addresses, or social IDs.

## Changing a choice later

- **New host:** deploy the same Docker image, copy env vars, point DNS.
- **New domain:** update `PUBLIC_BASE_URL`, `PUBLIC_SIGNUP_URL`,
  `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`,
  and the EAS `EXPO_PUBLIC_API_BASE_URL`; rebuild mobile only because
  the API URL is bundled.
- **New WhatsApp number/account:** swap token/number/WABA IDs and
  template names in host env; restart.
- **Different FB Page / IG account:** swap page/account IDs + tokens;
  restart. No code change. (Per program, a supervisor can instead
  disconnect/reconnect in Channel Settings — see
  [meta-connect.md](meta-connect.md).)
- **Meta connect app/configurations:** update `META_APP_ID`,
  `META_APP_SECRET`, and the two configuration IDs in host env,
  register the (possibly new) redirect URI + app domains in the Meta
  console, restart. Already-connected programs keep their stored
  tokens; supervisors reconnect only if the old app's access is
  revoked. Changing the mobile scheme means updating
  `META_CONNECT_APP_RETURN_URL` to match.
- **Different store account:** link EAS Submit to that account; keep
  bundle ID/package stable once a listing exists.


## Programs: what is per-program vs per-deployment

- **Per program (database, supervisor-editable in-app):** shelters
  (one city can host several isolated programs; city is descriptive
  only, never a uniqueness/isolation boundary),
  volunteer families, WhatsApp account/number/templates, Facebook
  Page, Instagram account, posting dry-run/live, branding shown on
  signup links (`/signup/<program-slug>/<shelter-slug>`).
- **Per deployment (environment):** host, domain, database, storage,
  store identity, encryption key, the Meta connect app/configurations
  supervisors connect through ([meta-connect.md](meta-connect.md)),
  and the fallback WhatsApp/social accounts used when a program has
  not configured its own.
- **Resolution order** for every send/post: program channel config
  (when enabled) → env config → console/dry-run. OTP from a signup
  link uses that program's WhatsApp account; returning-user login
  has no program context and uses the env/default account.
- Channel-config changes are audit-logged (who, when, which fields —
  never secret values). Secrets are write-only in the API: responses
  show only configured + masked last-4.

## Invite links

Use a distinct HTTPS hostname per environment. Set EXPO_PUBLIC_INVITE_HOST
to its bare hostname for the native build. Serve the web app there and
set PUBLIC_INVITE_URL to https://<hostname>/invite on the backend.
Invite pages use the current release ANDROID_UPDATE_URL and IOS_UPDATE_URL
for optional store buttons. After installing, reopen the original link. Configure IOS_TEAM_ID,
IOS_BUNDLE_IDENTIFIER, ANDROID_PACKAGE and ANDROID_SIGNING_SHA256 on the
web server. Use the identifiers from the corresponding signed builds and
comma-separated colon-delimited signing certificate fingerprints.

Check that /.well-known/apple-app-site-association and
/.well-known/assetlinks.json return the matching JSON without redirects.
Missing configuration returns 404. Rebuild both native apps and test
family and signup links from WhatsApp with and without the app installed.
For a generic Signup invite on either platform, sign in on the web and
reach the confirmation screen before installing. The server stores the
pending invite reference on the verified account. Sign in to the same
environment with the same number to resume and confirm in the app.
No signup happens until confirmation. A user who installs before
signing in must reopen the link. Store URLs never include invite tokens.
