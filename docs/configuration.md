# Configuration: every choice stays open

**Principle:** deployment host, domain, WhatsApp account, Facebook
Page, Instagram account, app-store accounts, and media storage are
*configuration*, never code. Choosing one later — or changing it —
means setting environment variables, not editing the codebase. This
page is the single matrix of those choices.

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
| Database | `DATABASE_URL` (or `PG*` vars) | Host secret manager | SQLite locally; production boot refuses without Postgres |
| Photo storage | `MEDIA_STORAGE_BACKEND` = `local`/`s3`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME`, `AWS_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_S3_CUSTOM_DOMAIN` | Host secret manager | Local disk; `s3` works with AWS/R2/B2/MinIO via endpoint URL |
| WhatsApp account & number | `WHATSAPP_PROVIDER` = `console`/`cloud`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANGUAGE` | Host secret manager | `console`: codes/messages logged, nothing sent; production boot refuses console |
| WhatsApp template names | `WHATSAPP_OTP_TEMPLATE`, `WHATSAPP_OFFER_TEMPLATE`, `WHATSAPP_CONFIRMED_TEMPLATE`, `WHATSAPP_REMINDER_1MONTH_TEMPLATE`, `WHATSAPP_REMINDER_1WEEK_TEMPLATE`, `WHATSAPP_RECOGNITION_TEMPLATE`, `WHATSAPP_FAMILY_INVITE_TEMPLATE` | Host env | Current default names; rename to match whichever account's approved templates |
| Facebook Page for posting | `SOCIAL_POSTING_ENABLED`, `FACEBOOK_POSTING_ENABLED`, `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_ACCESS_TOKEN`, `SOCIAL_POSTING_MODE`, `META_GRAPH_API_VERSION` | Host secret manager | Posting off; recognition posts stay drafts for manual posting |
| Instagram account for posting | `SOCIAL_POSTING_ENABLED`, `INSTAGRAM_POSTING_ENABLED`, `INSTAGRAM_BUSINESS_ACCOUNT_ID`, `INSTAGRAM_ACCESS_TOKEN`, `SOCIAL_POSTING_MODE` | Host secret manager | Posting off; drafts only. Instagram also needs a photo per post |
| Mobile API domain | `EXPO_PUBLIC_API_BASE_URL` | Local `.env`; **EAS environment variables** per profile (preview/production) | `http://localhost:8000/api/v1` (dev only) |
| App name / slug / scheme / version | `EXPO_PUBLIC_APP_NAME`, `EXPO_SLUG`, `EXPO_SCHEME`, `EXPO_PUBLIC_APP_VERSION` | Local `.env` / EAS env | `Annalakshmi` / `annalakshmi` / `annalakshmi` / `0.1.0` |
| iOS bundle ID (Apple account) | `IOS_BUNDLE_IDENTIFIER` | EAS env | `org.sewaseattle.annalakshmi` |
| Android package (Play account) | `ANDROID_PACKAGE` | EAS env | `org.sewaseattle.annalakshmi` |
| Expo/EAS owner + project | `EXPO_OWNER`, `EAS_PROJECT_ID` | EAS env / local `.env` | Unlinked; `eas init` under the chosen account supplies both |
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

## Production safety validation

With `APP_ENVIRONMENT=production` the backend refuses to boot and
lists every problem when: debug is on, the secret key is a
placeholder/short, `PUBLIC_BASE_URL`/`PUBLIC_SIGNUP_URL` are not real
https URLs, the domain is missing from `DJANGO_ALLOWED_HOSTS`, no
Postgres is configured, WhatsApp is still `console` or missing
token/number/templates, S3 storage is selected without bucket/keys,
or live social posting is enabled without that channel's ID/token.

## Social posting safety

Recognition posts are drafts by default. Live posting requires **all**
of: `SOCIAL_POSTING_ENABLED=true`, the channel switch
(`FACEBOOK_POSTING_ENABLED` / `INSTAGRAM_POSTING_ENABLED`),
`SOCIAL_POSTING_MODE=live`, and that page/account's ID + token.
Enabled-but-dry-run only logs what would post. Tagging includes only
adult members who granted `social_tagging` consent; posts never
contain phone numbers, DOBs, addresses, or social IDs of
non-consenting members.

## Changing a choice later

- **New host:** deploy the same Docker image, copy env vars, point DNS.
- **New domain:** update `PUBLIC_BASE_URL`, `PUBLIC_SIGNUP_URL`,
  `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`,
  and the EAS `EXPO_PUBLIC_API_BASE_URL`; rebuild mobile only because
  the API URL is bundled.
- **New WhatsApp number/account:** swap token/number/WABA IDs and
  template names in host env; restart.
- **Different FB Page / IG account:** swap page/account IDs + tokens;
  restart. No code change.
- **Different store account:** link EAS Submit to that account; keep
  bundle ID/package stable once a listing exists.
