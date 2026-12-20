# License decision — TODO, not yet decided

**Status: no license chosen.** The root `LICENSE` file is a placeholder.
This note exists so the project owners can make an informed decision; it
does not make the decision for them.

## Why this matters

- Without a license, default copyright applies: nobody outside the
  project may legally copy, modify, or redistribute the code, even if
  the repository is public. "Public on GitHub" is not the same as
  "open source".
- Contributors (including students) should know under what terms their
  work will be shared. The placeholder `LICENSE` tells them the choice
  is pending.
- Other Sewa chapters or similar charities might want to reuse this app.
  The license decides whether they can, and on what terms.
- The app handles personal data about families and minors. The license
  does not change privacy obligations (see [privacy.md](privacy.md)),
  but owners should be deliberate about who may run a copy of this
  system.

## Options

| Option | What it allows | Trade-offs |
| --- | --- | --- |
| **MIT** | Anyone may use, copy, modify, and redistribute, including commercially, with attribution. | Maximum reuse and goodwill; no obligation for others to share improvements back; someone could run a closed commercial version. |
| **Apache-2.0** | Like MIT, plus an explicit patent grant and trademark protection. | Slightly longer/legalistic; common for larger projects; still allows closed commercial use. |
| **AGPL-3.0** | Anyone may use/modify, but if they run a modified version as a network service, they must publish their source. | Keeps improvements open, including hosted copies; may deter some adopters and app-store distribution needs care (the mobile app binary vs. source obligations). |
| **Private / proprietary** (no open license) | Only the project team may use the code; repo stays private or public-but-unlicensed. | Full control; no community reuse; outside contributors need a clear agreement about ownership of their contributions. |

## Questions for the owners

1. Do we want other Sewa chapters / charities to run this app? Under
   what conditions?
2. Are we comfortable with commercial reuse?
3. Do we want improvements shared back (copyleft), or is permissive fine?
4. Who owns the code — Sewa Seattle, Annalakshmi, or individual
   contributors? Does that affect the choice?
5. Are there donor, grant, or organisational policies that require (or
   forbid) open source?
6. Should the mobile app and backend share one license?

## How to finish this

1. Owners pick an option above (get legal advice if unsure — this note
   is not legal advice).
2. Replace the root `LICENSE` placeholder with the full license text
   (GitHub's license picker generates it) and add the copyright holder
   and year.
3. Update the README "License" section and delete or archive this note.
4. Announce the choice to contributors, since earlier contributions were
   made while the decision was pending.
