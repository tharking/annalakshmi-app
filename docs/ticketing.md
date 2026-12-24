# Ticketing: GitHub Issues

Seeded 2026-12-23. Tracking epic: issue #1. Seed issues #2-#10 cover core
testing, name cleanup, production hardening, Railway cron, branch
protection, collaborators, license, Meta App Review token, feedback deck.

## Rules

- No real family/shelter data, phone numbers, tokens, or secrets in issues,
  comments, or screenshots. Synthetic examples only.
- One issue = one outcome, acceptance criteria as checkboxes.
- Close via PR: `Closes #N`. Branch names: `issue-N-short-slug`.

## Labels (created)

Labels were auto-created (grey, no description) when first applied via the
API. A repo admin should set colors/descriptions in Issues > Labels.

| Label | Meaning |
|---|---|
| `type: feature` / `type: chore` / `type: docs` / `type: decision` / `type: security` / `type: testing` | Kind of work (use default `bug` for defects) |
| `area: backend` / `area: mobile` / `area: whatsapp` / `area: infra` / `area: docs` / `area: product` | Where it lands |
| `priority: high` / `priority: medium` / `priority: low` | Owner-set priority |
| `status: ready` / `status: blocked` / `status: needs-decision` | Extra state beyond board column |

Suggested colors: type = blue shades, area = green shades,
priority: high = red, medium = orange, low = yellow,
status: blocked = dark red, needs-decision = purple, ready = teal.

## Milestones (manual: no API tool available)

Create in Issues > Milestones, then assign seed issues:

1. **M1 Core validation** - #2 core testing, #3 name cleanup, #10 feedback deck
2. **M2 Production hardening** - #4 hardening, #5 Railway cron, #9 App Review token
3. **M3 Launch readiness** - #6 branch protection, #7 collaborators, #8 license

## Project board (manual: no API tool available)

Projects > New project > Board, name `Annalakshmi`. Columns:
Backlog / Todo / In progress / In review / Done. Add all open issues,
enable the built-in auto-add workflow for this repository, and set
"item closed" to move to Done.

## Workflow

1. New work starts as an issue with type + area + priority labels.
2. `status: needs-decision` items wait for owner decision in the issue.
3. Move board card as work progresses; link PRs; close with evidence.
