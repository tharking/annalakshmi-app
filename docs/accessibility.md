# Accessibility

Issue #27 pass (Dec 26, 2026). Code-level fixes shipped; full WCAG
conformance is **not claimed** until the manual device checklist
below is run and recorded.

## Shipped in code

- Sign-in text scales with the phone font-size setting
  (`maxFontSizeMultiplier={2}`, container/input use min-height so
  the scroll layout reflows instead of clipping).
- Gold award text uses `goldText` (#7A5E00, 5.53:1 on gold tint);
  bright gold stays for rules/accents only.
- Switch OFF track uses `switchOff` (#6E6079): white OFF label and
  track edge pass AA / 3:1 non-text.
- Selected filter chips show a check mark and bold text, not color
  alone; programmatic selected state kept.
- Result counts (Signups, organizer cleanup/picker lists) are
  polite live regions, announced on filter change.
- `TextField` has a `required` prop: "(required)" label suffix,
  required in the accessibility label, `aria-required` on web.
  Volunteer-facing forms swept (onboarding, family profile,
  shelter form, signup/menu). Organizer dense forms swept
  Dec 27, 2026: Coordinator, Guardrail, invite-link, organizer
  tools, Program/channel settings, Role/volunteer management,
  and simulation fields that cannot submit blank use `required`;
  blank-allowed settings and alternatives are labelled optional.
  Search/filter fields are not marked required. Regression
  assertions in `test-accessibility.mjs` guard label-only
  required fields in those organizer screens.
- Confirm dialog moves accessibility focus to its title and
  announces title + message; photo zoom and Signups sheet are
  modal for assistive tech with labelled close.
- Input boundary uses the muted token so fields stay visible
  before focus.
- Contrast ratios are guarded by
  `mobile/scripts/test-accessibility.mjs` (in `test:scripts`).

## Contrast (key pairs, WCAG AA normal text = 4.5:1)

| Pair | Ratio |
| --- | --- |
| Body text on white | 17.16 |
| Muted on white | 5.81 |
| Purple on white | 12.28 |
| Gold text on gold tint | 5.53 |
| Warning on warning tint | 4.88 |
| Success on success tint | 4.61+ |
| White OFF on switch-off track | 5.81 |

## Manual checklist (before any conformance claim)

Run on a real device, record date/device/OS in issue #27:

- [ ] VoiceOver (iOS): sign in, filter Signups (count announced),
      open/close confirm dialog and filter sheet, focus lands
      sensibly after close.
- [ ] TalkBack (Android): same flows.
- [ ] 200% font size: sign-in with keyboard open (no clipping,
      arrow reachable), Signups, Profile, onboarding.
- [ ] Web keyboard only: tab order, visible focus, Escape closes
      dialogs/sheets, aria-required present on required fields.
- [ ] Color-blind check: selected chip, status pills, switch
      ON/OFF readable without color.
