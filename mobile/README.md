# Annalakshmi mobile (Expo React Native + TypeScript)

iOS + Android app for Sewa Seattle's Annalakshmi meal service.
Tagline: **Together We Serve Better**. Starting shelters: Porchlight,
Helen's Place, Auburn Shelter, Friends of Youth, Sophia's Way
(coordinators/admins can add more once the create endpoint exists).

## Run it

```bash
cd mobile
cp .env.example .env        # set EXPO_PUBLIC_API_BASE_URL for your setup
npm install
npm start                   # then scan the QR code with Expo Go
npm run android             # Android emulator / device
npm run ios                 # iOS simulator (macOS)
npm run typecheck
```

Backend URL notes (`.env`): default `http://localhost:8000/api/v1` works for
the iOS simulator. Android emulator: `http://10.0.2.2:8000/api/v1`.
Physical phone with Expo Go: your computer's LAN IP, e.g.
`http://192.168.1.20:8000/api/v1`, with the backend bound to `0.0.0.0`.

## EAS builds

`eas.json` has `development` (dev client, internal), `preview` (internal,
Android APK), and `production` profiles. App identity (name, slug,
scheme, bundle ID, package, EAS owner/project) comes from environment
variables in `app.config.ts` with current values as defaults, and the
preview/production API URL is an EAS environment variable
(`EXPO_PUBLIC_API_BASE_URL` per profile) — no placeholder URLs are
baked in. See [../docs/configuration.md](../docs/configuration.md).

```bash
npx eas-cli build --profile preview --platform android
npx eas-cli build --profile production --platform all
```

## How it is organised

- `src/api/` typed client for the agreed contract (DRF `Token` auth, token in
  expo-secure-store, friendly errors, paginated-or-array list handling).
- `src/context/AuthContext.tsx` session restore + WhatsApp OTP sign-in.
  Program-first: after login it fetches `auth/me` (its `programs`
  carry per-program roles) and `programs/mine/`; several programs means the selection screen is the
  first step, one auto-selects, and the switcher persists. Capabilities
  follow the role(s) in the selected program (supervisor / shelter
  coordinator / volunteer; same person, different roles per program).
  User != volunteer: a supervisor/coordinator with no family goes
  straight to their tools, never a family-registration wall; a user
  with no roles gets the join-program path.
- `src/navigation/` flows: signed out (public signup deep link
  `annalakshmi://signup/:programSlug/:shelterSlug`, sign-in, OTP),
  program selection, join-program (family registration, members,
  shelter pick), and the role-driven main app (tabs Home, Shifts,
  Signups for volunteers, Manage for supervisor/coordinator, Profile).
- `src/screens/RoleScreens.tsx` program selection, join program,
  supervisor hub, roster, volunteers + CSV upload (preview/confirm),
  volunteer detail/history, supervisors, shelter add/edit, coordinators.
- `src/screens/CoordinatorScreens.tsx` own-shelter management: shifts
  (add/delete with confirmed-assignment guard), assignments,
  applications, volunteer mapping, shelter menus, recognition queue.
- `src/screens/VolunteerScreens.tsx` open shifts + apply, applications,
  replacements, join/leave shelters, instant contributor joining,
  photo upload, claimed-volunteer self-service (cross-program history,
  family profile with FB/IG + consents, WhatsApp-verified phone change).
  Phone-only volunteers need no account: they host via the secure
  WhatsApp action link; the app can mint/share that link for them.
- `src/components/ui.tsx` shared Screen/Button/TextField/Card/ShelterPicker
  and loading/empty/error states. Screens never fake success: offline or
  server errors are shown, with a labelled fallback shelter list for pickers.
- `src/theme/` deep purple / maroon / gold / cream branding.
- `assets/` Annalakshmi logo (resized copy, uncropped), Sewa Seattle logo,
  generated icon/splash/favicon.

## Product rules reflected in the UI

- Family-as-unit fair scheduling, 2–3 services/year; WhatsApp offer with
  accept / decline / 3 alternates, reminders and replacement copy.
- Family members optional but recommended; DOB and Facebook/Instagram/
  WhatsApp IDs finish-later; adults verify their own phone; minors protected.
- Privacy who-sees-what: address/phone only coordinator + that Sunday's
  delivery volunteer; DOB/social private unless consent toggles are on.
- No shift in 3 months: join a hosted Signup as a contributor instantly.
  Contributor joining is unlimited; the host address is shared
  with the Signup team after joining.
- Awards per shelter by last-12-months services: top 5 Platinum,
  next 10 Gold, rest Silver.

## Dependencies added for role work

`expo-image-picker` (Signup photo upload), `expo-document-picker` +
`expo-file-system` (CSV volunteer upload), installed with
`expo install` for SDK 54-compatible versions.

Program-first role model and capabilities: see `../docs/roles.md`.

One-tap Meta connect for supervisors: see `../docs/meta-connect.md`.

expo-font is pinned to the SDK 54 range; do not let it float to latest.
