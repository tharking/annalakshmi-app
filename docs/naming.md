# Naming convention

- **Annalakshmi by Sewa Seattle** where attribution is needed: sign-in
  byline, legal pages, store listings, WhatsApp intro/footer, admin header.
- Plain **Annalakshmi** in-app.
- **Signups**, not Sundays. Sunday only as a weekday/date and inside
  Meta-approved WhatsApp template bodies (editing those needs resubmission).
- **Cook together** is the tagline only ("Cook together. Serve with
  love."); joining a hosted Signup is **Join as contributor**
  (instant, unlimited). Never "cooking party", "guest spots", or
  "ask to join" for a Signup.
- **Organizer**, not Program Supervisor / coordinator, in user-facing copy.
- No "Food Bank", no LEAD name/logo, no shelter list on the login screen.

## Documented exceptions (intentionally kept)

- Organizer-only "Program settings" (Organizer Manage > Setup > Program settings),
  Kamal-approved standing term.
- Meta-approved WhatsApp template bodies and template names
  (`sunday_cooking_slot`, `sunday_confirmed`, "Annalakshmi scheduling").
- Internal identifiers: package/bundle `org.sewaseattle.annalakshmi`,
  scheme `annalakshmi://`, Expo slug `annalakshmi-alpha`, models
  Program/Shift/Party, API fields, env vars, migration history.
- Seeded program row name (`DEFAULT_PROGRAM_NAME`) is a DB value; renaming
  it is a separate checked data step, not a copy sweep. UI shows
  `brand_name` "Annalakshmi".

## Grep proof (Dec 26, 2026 sweep)

Run from repo root; expect only the exceptions above:

```text
grep -rn "Food Bank" . --exclude-dir=node_modules
grep -rn "open Sundays" mobile/src
grep -rn "Sewa Annalakshmi" README.md docs mobile/src backend/apps backend/config
```
