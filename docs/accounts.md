# Service accounts

Accounts used to host, build, and deploy Annalakshmi. This page
records account names and ownership only.

**Never add secrets here.** No passwords, access tokens, API keys,
signing keys, payment details, or phone numbers. Secrets live in
the service's secret manager / environment variables (see
[configuration.md](configuration.md)).

| Service | Account / owner | Used for | Status |
|---|---|---|---|
| GitHub | `tharking` | Source repo `tharking/annalakshmi-app`, issues, PRs, CI | Active |
| Railway | Kamal, signed in with GitHub (`tharking`); workspace "tharking's Projects" | Alpha/staging backend, web, Postgres, Redis, crons | Active, staging only; no beta/production environment yet |
| Meta / WhatsApp | Business portfolio **Annalakshmi**; WhatsApp Business account **Annalakshmi**; developer app **Annalakshmi** | WhatsApp Cloud API sign-in codes and utility templates, business profile | Active; App Review approved |
| Google (dev) | `annalakshmi.app.dev@gmail.com` | Development Google account; current Google Play account (below) | Created; Google Voice number was not assigned |
| Expo / EAS | Signed in with GitHub `tharking`; organisation `tharkings-team`; project `annalakshmi-alpha` | Alpha internal builds, OTA updates, push registration | Project created; repo linked with EAS project ID (PR #60); alpha Android APK built Dec 25, 2026 |
| Apple Developer / App Store | Kamal Choudhary, individual enrolment; Apple Account `annalakshmi.app.dev@gmail.com` (same dev account as Google Play) | iOS builds, TestFlight, App Store | **Enrolled Dec 25, 2026**: US$99/year individual membership paid, auto-renew on, order W1626973951. Seller/developer name is **Kamal Choudhary**: Apple shows an individual account holder's exact legal name and does not allow a different display name such as Nakul & Kamal Choudhary. **Activated Dec 25, 2026**; team `C28PNB3KWY`. Bundle ID `org.sewaseattle.annalakshmi` registered; App Store Connect app record created (`ascAppId` `6852229426`) with draft metadata, screenshots, and privacy saved. Not submitted for review; TestFlight build 5 uploaded Dec 25, 2026 and processing in App Store Connect |
| Google Play (Parth attempt) | `zorro.parth@gmail.com`; developer name **Parth Choudhary** | Android internal testing and Play Store | Account created Dec 25, 2026; identity verification pending. Age risk: Parth is 12, so verification may not pass. Do not rely on this account until Google approves it |
| Google Play (Kamal original) | `kamal.choudhary@gmail.com`; developer name **Kamal Choudhary** | Former Play developer account | Closed Jul 26, 2022 for inactivity. Google says it cannot be reactivated, and a new developer account cannot be created under the same Google account. The developer name **Kamal Choudhary** is already registered, so it cannot be reused |
| Google Play (current) | `annalakshmi.app.dev@gmail.com`; developer name **Nakul & Parth Choudhary**; payments/legal profile **Kamal Choudhary** (Kamal's name and card) | Android internal testing and Play Store | Account created Dec 25, 2026; $25 registration fee paid. Trader status declared **Non-trader**; identity verified, Android-device verification done, and contact phone verified Dec 25, 2026. Android draft app **Annalakshmi** (`org.sewaseattle.annalakshmi`) created Dec 25, 2026; internal-testing AAB, store listing, real-UI screenshots, and declarations saved as draft. Not rolled out to testers, not sent for review, not production-published |

## Notes

- Railway deploys from GitHub `main`. Alpha is the staging
  environment; beta and production are separate environments to
  create later (see [release-tracks.md](release-tracks.md)).
- Expo alpha project: `@tharkings-team/annalakshmi-alpha`.
  `mobile/app.config.ts` defaults `owner` to `tharkings-team`,
  `slug` to `annalakshmi-alpha`, and the EAS project ID to the
  alpha project (PR #60); `EAS_PROJECT_ID` can override it for
  beta/production. The project ID is an identifier, not a secret.
  `EXPO_TOKEN` is a secret and must never be committed.
- Store publisher names are a maintainer decision recorded here so
  enrolment uses the right names. Google Play was planned as
  **Parth Choudhary**, but that account has the identity/age risk
  above and Kamal's original Play account is permanently closed, so
  the current Play account uses developer name
  **Nakul & Parth Choudhary** under
  `annalakshmi.app.dev@gmail.com` with Kamal Choudhary as the
  payments/legal profile. For Apple, **Nakul Choudhary** as seller
  would require Nakul himself to enrol as an adult; Kamal chose
  individual enrolment on Dec 25, 2026 (US$99/year, auto-renew
  on, order W1626973951), so the App Store seller is
  **Kamal Choudhary**. Do not enrol under a different name
  without updating this page first.
- iOS alpha/TestFlight: bundle ID `org.sewaseattle.annalakshmi`.
  EAS profile `alpha-testflight` (store distribution, alpha
  channel, staging API) builds for TestFlight; profile `alpha`
  stays internal/ad-hoc for Android APK and registered iOS
  devices. App Store Connect app record exists (`ascAppId`
  `6852229426`, team `C28PNB3KWY`, bundle ID registered;
  draft metadata, screenshots, and privacy saved Dec 25,
  2026, not submitted). EAS signing credentials were set up
  with an App Store Connect API key (stored outside this repo);
  TestFlight build 5 was uploaded Dec 25, 2026 and is
  processing in App Store Connect. Internal testers still need
  adding once processing finishes. None of those credentials
  belong in this repo. See
  [release-tracks.md](release-tracks.md).
- WhatsApp sender/profile details are in
  [whatsapp-setup.md](whatsapp-setup.md). Keep phone numbers out
  of this page. Token last rotated Dec 26, 2026 (revoke-all, then
  replacement permanent token in Railway staging); see the rotation
  note and caveat in whatsapp-setup.md.
