# App notifications (inbox + push) mirroring WhatsApp

Every WhatsApp message the system sends also lands in the
recipient's in-app inbox (bell at the top-right of Home, unread
badge), with the same buttons. Tapping a button in the app runs
the exact WhatsApp quick-reply handler
(`communications/inbound.handle_button_payload`); a WhatsApp tap
marks the inbox row actioned. Whichever channel acts first
wins — the other becomes "already done". That is the dedupe
rule, enforced by `AppNotification.actioned_at` under a row lock.

## Deliberate exclusions (only-fix-if-better)

- **OTP codes are never mirrored.** An inbox copy would defeat
  the code.
- **Channel tests are not mirrored.**
- **Policy-blocked WhatsApp attempts are not mirrored** (STOP /
  opted out / manual-only offers / minor with no adult contact).
  Mirroring them would bypass the opt-out the family chose;
  their state is already on Home / Signups.
- **Secure action links / URLs are stripped** from the stored
  body. The inbox deep-links inside the signed-in app instead
  (`deep_link.route`: signups / family_profile / manage /
  profile).
- **Push is a separate opt-in from WhatsApp, asked just-in-time
  from the Push toggle only — never on sign-in (see
  [permissions.md](permissions.md)).** The inbox always
  exists; `AppNotificationPreference.push_enabled` gates push
  only. Turning WhatsApp off never turns push on, or vice versa.
- **Test (555) numbers** get the inbox, never an external push,
  and never a real WhatsApp send.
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

Android push additionally needs FCM credentials in EAS
(`eas credentials`); iOS push needs the Apple Developer account
and APNs key in EAS. Neither is needed for the inbox.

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
