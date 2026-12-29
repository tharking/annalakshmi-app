# Release tracks: alpha, beta, production

> **Beta feedback phase (Dec 25, 2026, Kamal):** beta store
> tracks (Play closed testing, iOS external TestFlight) run on
> the **staging backend** so invited families can give feedback
> on real data. The EAS `beta` profile therefore points at the
> staging API with channel `beta`; switching beta/production to
> a production backend later is an EAS env/config change plus
> OTA, not a redesign. The separate beta environment described
> below remains the later production-grade step. Keep beta
> invite-only, keep the 555 test organizer private, and clear
> it before any public production release.

Three tracks, one codebase. **Most releases are over the air
(OTA)**; a store build is only for native changes.

| Track | Who | Backend | Sign-in | App channel |
|---|---|---|---|---|
| **Alpha** | Internal (organizers, builders) | Existing staging environment, real data, `APP_ENVIRONMENT=alpha` (alias of `staging`) | Open on staging link; test organizer exists | EAS profile `alpha`, channel `alpha`, staging API |
| **Beta** | Opt-in few invited families | Separate environment/database/Redis/media/secrets, `APP_ENVIRONMENT=beta`, **not created yet** | Invite-only: beta allowlist (below) | EAS profile `beta`, channel `beta`, beta API |
| **Production** | Everyone | Separate environment, `APP_ENVIRONMENT=production`, **not created yet** | Open | EAS profile `production`, channel `production`, production API |

No beta or production environment exists yet, and none is created
by this change. Creating one is a maintainer decision with cost
(see `docs/production-readiness.md`).

## Data isolation

Each track is a separate Railway environment with its own
Postgres, Redis, media storage, and secrets. Nothing is shared:
alpha data never flows to beta/production automatically, WhatsApp
tokens and Django secrets are per-environment, and the beta /
production databases start empty (seed shelters/organizers
deliberately, never copy staging). The 555 test organizer,
simulation links, demo seed, and pattern test numbers are dead
on beta and production; only explicitly listed test numbers work
there, exactly as in production before.

Beta and production share production-grade boot validation
(`production_config_errors`): a beta deploy with debug on, a weak
secret, or missing WhatsApp config refuses to start.

## Beta invite list

Beta sign-in is gated before any WhatsApp code is sent. A number
may sign in on beta when it is:

- on the program beta list (organizer Manage > Setup > Program settings
  > Beta invite list, add/remove by number, audit-logged), or
- in the `BETA_ALLOWLIST_PHONES` environment variable (bootstrap
  list for the first organizers), or
- an organizer/staff account, or an explicitly listed test number.

Everyone else gets a plain message: the app is in a small beta
and an organizer can add them. Alpha has no gate; production has
no gate. Blocked numbers still cannot host/join/deliver on any
track.

## OTA updates (the normal release)

Expo Updates is configured in `mobile/app.config.ts`:

- Each EAS build profile bakes its channel (`alpha`, `beta`,
  `production`). An OTA publish goes to one channel only:
  `eas update --channel beta --message "..."`.
- `runtimeVersion` policy is `appVersion`: an OTA update reaches
  only native builds with the same app version/runtime. JS,
  screens, copy, and most fixes ship OTA with no store review
  and no user action. The app checks on load and also offers
  Profile > App version > Check for updates; a downloaded update
  applies on next launch (or restart now from Profile). We never
  force a restart mid-task.
- Promote in order: publish to `alpha`, verify on staging,
  publish the same update to `beta`, then `production`.
- Web always serves the latest bundle; OTA is native-only.

### When a store build IS required

Bump `EXPO_PUBLIC_APP_VERSION` (new runtime) and build/submit
when a change touches native code:

- new/changed native module or Expo SDK upgrade,
- new permission or purpose string,
- icon, splash, bundle ID/package, scheme,
- push notification native config.

Old runtimes keep receiving OTA updates published for their
runtime until the backend minimum (below) retires them.

## Backend compatibility and feature flags

`GET /api/v1/app-config/` (public, no user data) returns the
track, `beta_invite_only`, `min_supported_app_version`,
`latest_app_version`, `maintenance_message`, and feature flags
(`profile_picture`, `push_notifications`, `auto_scheduling`),
all from environment variables. The app sends
`X-App-Version` / `X-Release-Track` when checking.

- Keep backend APIs backward compatible for at least the
  previous app version; additive changes only within a runtime.
- Raise `MIN_SUPPORTED_APP_VERSION` only when an old build truly
  cannot work; those users are told to update from the store
  (OTA cannot fix a native/runtime mismatch).
- Flip a feature flag off to disable a broken feature without a
  release; flags default on.
- Force update gate (Dec 28 2026): app-config also returns
  `force_update_enabled`, `min_android_version_code`,
  `min_ios_build_number`, latest build numbers,
  `force_update_after` (grace end date, inclusive),
  `update_message`, and per-platform update URLs, all env-driven
  (`FORCE_UPDATE_ENABLED`, `MIN_ANDROID_VERSION_CODE`,
  `MIN_IOS_BUILD_NUMBER`, `LATEST_ANDROID_VERSION_CODE`,
  `LATEST_IOS_BUILD_NUMBER`, `FORCE_UPDATE_AFTER`,
  `UPDATE_MESSAGE`, `ANDROID_UPDATE_URL`, `IOS_UPDATE_URL`).
  Defaults: Android vc5 / iOS build 9 minimum and latest, grace
  through 2027-01-04. The app checks OTA first on launch and
  reloads before use, soft-prompts daily below latest within
  grace, and hard-blocks below-minimum native builds after grace
  before sign-in. Offline with no cached config fails open; a
  cached blocked config stays blocked. Emergency rollback is
  `FORCE_UPDATE_ENABLED=false`. Organizer editing is phase 2;
  env/Railway config is the control for now. Production must
  point update URLs at the public stores, never TestFlight or
  internal opt-in links.

## Versioning

- App version (`EXPO_PUBLIC_APP_VERSION`): bump for native/store
  releases; it is also the OTA runtime.
- Native build numbers: EAS remote auto-increment
  (`appVersionSource: remote`, production `autoIncrement`).
- Backend: git tags `backend-vX.Y.Z` on release; migrations are
  backward compatible (additive first, destructive a release
  later) so rollback never needs a down-migration.

## Rollback

- **OTA:** republish the previous update to the channel
  (`eas update --channel beta` from the previous commit), or
  roll back the channel in the EAS dashboard. Users get it on
  next check/launch.
- **Backend:** redeploy the previous tagged image/commit in
  Railway. Backward-compatible migrations make this safe.
- **Feature:** turn the feature flag off first; it is faster
  than any deploy.
- **Store build:** cannot un-ship; halt the phased rollout in
  App Store Connect / Play Console and ship a fixed build.

## Before first beta/production build

1. Maintainer approves creating the environment and its cost.
2. Create Railway environment (backend, web, Postgres, Redis,
   crons) with fresh secrets; set `APP_ENVIRONMENT=beta` (or
   `production`), `BETA_ALLOWLIST_PHONES` for first organizers.
3. Point the EAS profile API URL at the real domain (the
   `.invalid` placeholders in `mobile/eas.json` must be replaced
   via EAS environment variables; a build with a placeholder
   cannot reach a backend, by design).
4. `eas init` once under the owning Expo account, set
   `EAS_PROJECT_ID`; OTA and push turn on from that.
5. Beta: invite the first families in Program settings, publish
   OTA to `beta`, watch, then promote to `production`.

## iOS alpha on TestFlight

Apple Developer enrolment is complete (individual, seller
Kamal Choudhary; see [accounts.md](accounts.md)). The alpha
iOS build goes to TestFlight, not ad-hoc, so testers install
from the TestFlight app with no device registration:

- Build: `eas build --profile alpha-testflight --platform ios`
  (store distribution, `alpha` OTA channel, staging API, same
  env as the Android alpha APK). Profile `alpha` remains
  internal distribution: Android APK, and iOS only for
  registered devices.
- Submit: `eas submit --profile alpha-testflight --platform ios`
  once the App Store Connect app record exists. Set its
  numeric Apple ID as `ascAppId` in the submit profile then;
  it is an identifier, not a secret.
- One-time credential steps, Kamal only, never in this repo:
  create the App Store Connect app record for bundle ID
  `org.sewaseattle.annalakshmi`; let EAS sign in to Apple
  interactively once to create the distribution certificate,
  provisioning profile, and APNs push key (or store an App
  Store Connect API key in EAS secrets instead); add internal
  TestFlight testers by Apple Account email.
- Alpha points at staging with real volunteer data, so
  TestFlight testers stay internal (organizers/builders) and
  the build is never promoted to external testing or the
  App Store as-is. Beta/production iOS builds use their own
  profiles, environments, and review.
- `ITSAppUsesNonExemptEncryption: false` is declared in
  `mobile/app.config.ts` (standard HTTPS only), so uploads do
  not stop for export-compliance questions.
