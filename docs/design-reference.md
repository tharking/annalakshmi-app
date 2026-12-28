# Design reference — designer mocks (Dec 25, 2026)

Kamal approved the look of a set of designer mock screenshots
(landing, volunteer home, Signups, host party, organizer,
notifications, thank-you) and asked why the real app cannot look
like them. The mock images themselves are preserved outside git
(they carry team-member names); this doc records the audit so
collaborators can apply the same hierarchy with real data.

## Why the mocks read stronger

Same palette/type as the Dec 24 design system, but ranked harder:

1. Eyebrow label + one-line subtitle under every title.
2. Date-first hero, gold status pill, two actions.
3. "Coming up" widget cards: one job each (menu, delivery/host,
   family seva, reminder), status pill right, whole card tappable.
4. Organizer stat tiles instead of a totals sentence.
5. Signup rows: maroon left accent bar + solid role pill right.
6. Tinted surfaces (purple/maroon/gold) rank cards; all-white
   cards on paper rank nothing.
7. Gold rule under titles; bigger title-to-body contrast.

## Adopted in the app (real summary data only)

- `Eyebrow`, `WidgetCard`, `StatTiles` in
  `mobile/src/components/ui.tsx`; `light` Button variant for
  secondary actions on the dark hero.
- Home: eyebrow + next-service subtitle, gold rules, hero with
  Menu + Invite/Delivery actions, Coming-up widgets (menu state,
  hosting/delivery status), seva widget + history stat tiles,
  reminder widget, accent-bar Signups-ahead rows, organizer
  stat tiles (shelters / families serving / meals, tappable).

## Not adopted

Alerts tab (bell inbox is the design), invented Host party /
Thank-you screens, mock counts/dates, marketing copy on landing
(entry stays branding + phone + Go, full transparent logo lockup
with by-Sewa-Seattle byline). Screenshots for stores must be real
captures with fictional data, never mocks.
