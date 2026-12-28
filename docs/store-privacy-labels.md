# Store privacy declarations: telemetry Phase A

Update these in the same release that starts diagnostics
collection (mobile OTA that first sends events/errors). Backend
collection endpoints ship first and store nothing until a client
sends; declarations must match what is actually collected, per
docs/privacy.md. No data is sold, shared for advertising, or used
for tracking across apps. No third-party analytics/crash SDK.

## What telemetry collects

- Crash diagnostics: error type/message/stack trace, screen name,
  app version, build number, OTA update id, platform, OS version.
- Usage events (allowlist only): app open, screen viewed (name
  only), Signup started/completed, invite accepted/declined/
  skipped, alternate date picked, menu set, supply claimed, photo
  uploaded (event only, not the photo), OTP requested/verified
  (event only, never the code), OTA applied, API error
  (endpoint pattern + status).
- Identity: hashed family id computed server-side. No phone, name,
  email, payment handle, home address/ZIP, message body, photo,
  shelter contact detail, minor data, OTP, or token in telemetry.
- Diagnostics opt-out in Profile > My privacy choices; server
  discards ingest when off. Retention 90 days, then deleted.

## Google Play Data Safety (declare)

- App activity > App interactions: collected, not shared,
  optional (opt-out), purpose App functionality + Analytics.
- App info and performance > Crash logs: collected, not shared,
  optional (opt-out), purpose App functionality.
- App info and performance > Diagnostics: collected, not shared,
  optional (opt-out), purpose App functionality.
- Device or other IDs: hashed family id is an app-scoped
  pseudonymous id; declare under Device or other IDs if Play
  requires it for the hashed identifier, not shared, purpose App
  functionality/Analytics. Do not declare advertising ID (not
  collected).
- Data encrypted in transit: yes. Deletion: 90-day automatic
  deletion plus account deletion request path in the privacy
  policy.

## Apple App Privacy labels (declare)

- Usage Data > Product Interaction: collected, linked to the
  hashed family identity only, purpose App Functionality +
  Analytics, not used for tracking.
- Diagnostics > Crash Data and Performance Data: collected,
  linked to the hashed family identity only, purpose App
  Functionality, not used for tracking.
- Identifiers > User ID: hashed family id only (no phone/name in
  telemetry), purpose App Functionality/Analytics, not tracking.
- No data used to track you. No third-party advertising or
  analytics SDKs.

## Checklist for the collecting release

- [ ] Privacy policy (in-app + /privacy/) matches this file.
- [ ] Play Data Safety updated before the OTA reaches testers.
- [ ] Apple privacy labels updated before the build/OTA ships.
- [ ] Diagnostics opt-out visible in Profile > My privacy choices.
- [ ] cleanup_telemetry cron running daily (90-day retention).
