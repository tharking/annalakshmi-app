<!-- Fictional data only: no real names with phone numbers, addresses,
     photos, or secrets anywhere in this PR, screenshots included.
     AI assistants: read AGENTS.md first, including hard rule 5,
     the 3-ring privacy model (full contract in docs/privacy.md). -->

## What changed

<!-- One issue / one idea, small PR (AGENTS.md hard rule 7: split
     multi-issue work into a sequence of small PRs). Link the issue
     as "Part of #123"; use a closing keyword only if merge +
     staging verification will truly complete it (hard rule 8:
     never close issues before merge and staging verification). -->

## Why

<!-- The volunteer/organizer problem this solves. -->

## How I tested it

- [ ] Backend: `python manage.py test` (and `makemigrations --check` if models changed)
- [ ] Mobile: `npm run typecheck`
- [ ] Manual check described below (fictional data only, console WhatsApp)

<!-- Commands run and what you observed. Say plainly if something failed. -->

## Screenshots (UI changes)

<!-- Fictional data, realistic names, no numbers in names. -->

## Privacy check

- [ ] No real volunteer data or secrets in code, tests, or screenshots
- [ ] No new exposure of minors, phone numbers, or home addresses
- [ ] Visibility follows the 3-ring model (AGENTS.md hard rule 5,
      docs/privacy.md); any visibility change updates docs/privacy.md
      and `tests_privacy_rings.py` in this PR
- [ ] No real WhatsApp messages sent during testing
