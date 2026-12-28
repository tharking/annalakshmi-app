# App notifications (inbox + push), decoupled from WhatsApp

Every notice lands in the recipient's in-app inbox (bell at the
top-right of Home, unread badge) and attempts push, whether or
not WhatsApp was sent. WhatsApp is a second leg with its own
eligibility: adult only, not STOP/opted-out, not a blocked
number, not a 555 test number, family opt-in policy for Signup
messages, and a configured approved template for that kind.
WhatsApp-off therefore never silences the app. Tapping a button
in the app runs the exact WhatsApp quick-reply handler
(`communications/inbound.handle_button_payload`); a WhatsApp tap
marks the inbox row actioned. Whichever channel acts first
wins — the other becomes "already done". That is the dedupe
rule, enforced by `AppNotification.actioned_at` under a row lock.
Event notices also carry a `dedupe_key` so a repeated dispatch
of the same event to the same recipient sends nothing twice.

## Deliberate exclusions (only-fix-if-better)

- **OTP codes are never mirrored.** An inbox copy would defeat
  the code.
- **Channel tests are not mirrored.**
- **WhatsApp-blocked notices still land in the inbox** (STOP /
  opted out / manual-only / blocked number / template not yet
  approved): those gates are WhatsApp-only. The blocked WhatsApp
  attempt is logged with its reason for organizer visibility.
- **Secure action links / URLs are stripped** from the stored
  body. The inbox deep-links inside the signed-in app instead.
  Signup notifications carry the exact Signup and action:
  `deep_link.route = signup_detail` with
  `params: {shift_id, section}` where section is one of
  overview / people / menu / supplies / contributions / invites /
  delivery / photos / post, landing on the Signup detail page
  with that subpage open (Back returns to the landing). Linked
  shelters resolve to the primary grouped Signup. Old inbox rows
  are upgraded on read when their reference still resolves;
  unknown/deleted references keep the list fallback
  (signups / family_profile / manage / profile). Approved
  WhatsApp templates cannot carry a per-Signup app URL (template
  parameters strip URLs; the invite template button is a static
  "Open Annalakshmi"), so WhatsApp template messages open the
  app while inbox, push, share/invite links and in-app View
  Signup links land on the exact Signup and action.
- **Push is ON by default, separate from WhatsApp** (Kamal,
  Dec 28 2026; see [permissions.md](permissions.md)). The inbox
  always exists; `AppNotificationPreference.push_enabled`
  defaults true and gates push only. After onboarding the app
  shows an education screen about Signup changes and invites
  to help serving meals; only Allow shows the OS prompt, once
  per user/device, unless the preference was turned off in the
  app. Not now and an OS denial are respected and never
  rewritten as an opt-out. Turning
  WhatsApp off never turns push on, or vice versa.
- **Test (555) numbers** get the inbox, never an external push,
  and never a real WhatsApp send (console dev log locally).
- **Config-gated templates** (`signup_update`, `organizer_alert`,
  `account_update`, `family_join_decision`, `signup_pics_needed`,
  and `signup_invite` before approval) are inbox+push until Meta
  approves them and the template name is configured; unrelated
  approved templates are never borrowed. See
  [whatsapp-templates.md](whatsapp-templates.md).
- **Blocked numbers** keep sign-in, history and inbox; signup
  actions still fail in the shared handler (`number_blocked`).
- **Minors** never receive notifications; family messages route
  to the adult contact as before.
- Rows addressed to a specific user (organizer claim notices,
  phone-change notices) are visible only to that user. Family
  rows are visible to the family account (one number, one
  family).

## API

| Endpoint | Who | What |
| --- | --- | --- |
| `GET /me/notifications/` | signed in | Inbox (latest 100) + `unread_count` |
| `POST /me/notifications/read-all/` | signed in | Mark all read |
| `POST /me/notifications/<id>/read/` | signed in | Mark one read |
| `POST /me/notifications/<id>/action/` `{action}` | signed in | Same handler as the WhatsApp button; `already_done` when resolved on either channel |
| `GET/POST /me/notifications/preferences/` | signed in | Push on/off |
| `POST /me/push-devices/` | signed in | Register Expo push token (moves to latest sign-in on a shared phone) |
| `DELETE /me/push-devices/` | signed in | Remove token |

## Push

`expo-notifications` + `expo-device` + `expo-constants`
(SDK 54). Registration (`mobile/src/utils/push.ts`) no-ops until
a physical device, an EAS project id in the build, and user
permission all exist. The backend sends via the Expo push API
and disables tokens Expo reports as `DeviceNotRegistered`.
Push payload: title, short body, `notification_id` + `deep_link`.

Firebase project `annalakshmi-be0b6` is wired through
`mobile/google-services.json` and `mobile/GoogleService-Info.plist`
(public app identifiers). The FCM V1 service-account key and APNs
key live only in EAS credentials, never in git. Native builds are
required after credential/config changes; OTA cannot add them.

## Test builds (staging)

`mobile/eas.json` profiles:

- `preview` — internal distribution, Android APK, staging API.
  iOS internal builds need an Apple Developer account and
  registered device UDIDs.
- `preview-simulator` — iOS simulator build, staging API, no
  Apple account needed (still needs an Expo account).
- `development` — dev client, local API.
- `production` — store builds later; API URL comes from EAS
  environment variables, never baked staging.

Blockers are account identity/payment only: Expo account
(`eas login` or `EXPO_TOKEN`, then `eas init` for the project
id), Apple Developer Program ($99/yr, organization needs
D-U-N-S) for iOS device/TestFlight builds, Google Play Console
($25 one-time) for Play internal testing. Android APK internal
builds need only the Expo account.
