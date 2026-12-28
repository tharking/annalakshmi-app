# App permissions (just-in-time)

Rule: **nothing is asked at sign-in, signup, or on opening a
screen.** A system prompt appears only after the person taps the
action that needs it, with the reason on that screen first. If
they say no, the app still works through the other channel, and
when the OS will not ask again the screen offers **Open phone
settings** plus a check-again action.

| Permission | When asked | Why | If denied |
| --- | --- | --- | --- |
| Notifications (push) | Turning the Push toggle on, on the Notifications screen | Signup offers/reminders on the phone, same buttons as WhatsApp | WhatsApp + in-app inbox unchanged; toggle stays off; Settings recovery shown |
| Camera | Tapping **Take photo** on Upload photos | Cook-together pictures for the thank-you post | Pick pictures already taken; Settings recovery shown |
| Photos | Only if the system picker refuses (older OS). Current iOS/Android system pickers need no broad library permission, so picking usually asks nothing | Choosing exactly the pictures to upload | Settings recovery shown; nothing else in the library is ever read |
| Files (CSV import) | Never as a permission: the system document picker / browser file chooser hands over only the chosen file | Organizer volunteer/history import | Paste CSV instead |
| Location | **Never.** Blocked in the Android build (`ACCESS_FINE/COARSE_LOCATION`); no iOS purpose string | Shelter/host addresses are typed and shared by people, never tracked | n/a |
| Contacts | **Never.** Blocked in the Android build (`READ_CONTACTS`); no iOS purpose string | Family numbers are typed by the family | n/a |
| Microphone | **Never.** `microphonePermission: false` + `RECORD_AUDIO` blocked; photos only, no video | Nothing records audio | n/a |

## Where it lives

- `mobile/src/utils/permissionLogic.ts` — pure decisions
  (granted / request / settings / unsupported) + rationale and
  denied copy. Unit tests: `cd mobile && npm run test:permissions`.
- `mobile/src/utils/permissions.ts` — camera/photos requests and
  `openAppSettings()` recovery.
- `mobile/src/utils/push.ts` — push registration.
  `registerForPushNotifications({ prompt: false })` on sign-in
  only re-registers an already-granted device and never prompts;
  `{ prompt: true }` is called only from the Push toggle tap.
- `mobile/app.config.ts` — iOS purpose strings
  (`cameraPermission`, `photosPermission`,
  `microphonePermission: false`) and Android `blockedPermissions`.
  Changing these needs a new native build to take effect.

## Web fallbacks

- Push: not offered on web; the Notifications screen says so and
  the inbox + WhatsApp carry the same actions. No toggle is shown.
- Camera: no Take photo button on web; Pick pictures uses the
  browser file picker (which may offer the camera on phones).
- Photos/files: browser picker, no permission prompt.
- Open phone settings is a no-op on web and is never shown there.

## Store notes

- iOS: purpose strings name the thank-you post use. No location,
  contacts, or microphone strings exist, so those prompts can
  never appear.
- Android: `POST_NOTIFICATIONS` is requested at runtime from the
  toggle (Android 13+); camera only from Take photo. Broad
  storage access is not requested by app code; the system photo
  picker is used first.
- Profile picture uses the same just-in-time camera/photos flow
  from Profile only; it is optional and never asked at signup.
- Push uses Expo project + FCM/APNs credentials in EAS; native build required
  before a device token can be issued (see
  [notifications.md](notifications.md)). Permission UX works
  before that; registration reports `no_project` honestly.
