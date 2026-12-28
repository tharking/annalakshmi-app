# App permissions

Rule: **camera/photos are just-in-time** — a system prompt
appears only after the person taps the action that needs it,
with the reason on that screen first. **Push is ON by default**
(Kamal, Dec 28 2026): the saved preference defaults true and
after onboarding an education screen explains Signup changes
and invites to help serving meals; only Allow shows the OS
notification prompt, once per user/device, unless the person
turned push off in the app or already answered on that device.
Not now does not ask the OS or become an in-app opt-out. An OS
denial is respected (no re-prompt on launch, and it is not
rewritten as an in-app opt-out; allowing notifications in
phone settings later turns push on). If they say no, the app
still works through the other channel, and when the OS will
not ask again the Notifications screen offers **Open phone
settings** plus a check-again action.

| Permission | When asked | Why | If denied |
| --- | --- | --- | --- |
| Notifications (push) | Education screen once after onboarding (preference ON by default); OS prompt only on Allow, or turning the Push toggle on | Changes to your Signup, invites to help serving meals, reminders | Not now/OS denial: WhatsApp + in-app inbox unchanged; not re-asked on launch; Settings recovery shown; preference stays on |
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
  `preparePushOnByDefault(userId)` runs once past onboarding: it
  reads the saved preference (default true), re-registers an
  already-granted device, or returns `education` without asking
  the OS. The modal in `NotificationScreens.tsx` explains the
  value; `completePushEducation(userId, allow)` remembers either
  choice per user/device and only Allow shows the OS prompt.
  Opt-out, a previous answer, and a final OS denial are all
  respected without prompting.
  `{ prompt: true }` is also called from the Push toggle tap.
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
  one-time default-on prompt or the toggle (Android 13+); camera only from Take photo. Broad
  storage access is not requested by app code; the system photo
  picker is used first.
- Profile picture uses the same just-in-time camera/photos flow
  from Profile only; it is optional and never asked at signup.
- Push uses Expo project + FCM/APNs credentials in EAS; native build required
  before a device token can be issued (see
  [notifications.md](notifications.md)). Permission UX works
  before that; registration reports `no_project` honestly.
