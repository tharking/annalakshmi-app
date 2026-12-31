// "Invite me to serve" rename guards (Kamal, Dec 31 2026; #85
// closed as covered, no separate signup-alert toggle).
import assert from 'node:assert';
import { readFileSync, readdirSync } from 'node:fs';
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

const card = read('src/components/guardrails.tsx');
for (const s of [
  "INVITE_SERVE_TITLE = 'Invite me to serve'",
  'only a few families at a time and remind you before ',
  'Nothing ',
  'is assigned until we accept',
  'decline or ask for ',
  'Turn on invitations',
  'Volunteer invitations on',
  'Volunteer invitations off',
]) assert.ok(card.includes(s), `card copy ${s}`);

const home = read('src/screens/HomeScreens.tsx');
assert.ok(home.includes('AutoSchedulingStatusCard')
  && home.includes('auto_scheduling_enabled'),
  'home persistent card when off');
assert.ok(!card.includes('Not now'), 'invite card not dismissible');
const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('AutoSchedulingStatusCard'),
  'signups empty prompt card');
assert.ok(main.includes('join as a contributor'),
  'signups contributor first');
assert.ok(main.includes('data.family.auto_scheduling'),
  'signups persistent card when off');
assert.ok(!main.includes('Not now'), 'signups card not dismissible');

// No user-facing "auto-scheduling" string remains in mobile src
// (comments and the API path auto-scheduling/ are internal).
const walk = (dir) => readdirSync(new URL(`../${dir}`, import.meta.url),
  { withFileTypes: true }).flatMap((e) => (e.isDirectory()
  ? walk(`${dir}/${e.name}`) : [`${dir}/${e.name}`]));
for (const file of walk('src')) {
  if (!/\.(ts|tsx)$/.test(file)) continue;
  for (const line of read(file).split('\n')) {
    const trimmed = line.trim();
    if (trimmed.startsWith('//') || trimmed.startsWith('*')
      || trimmed.startsWith('/*')) continue;
    const strings = line.match(/'[^']*'|"[^"]*"|`[^`]*`|>[^<]*</g) ?? [];
    for (const s of strings) {
      assert.ok(!/[Aa]uto-scheduling/.test(s)
        || s.includes('auto-scheduling/'),
      `${file}: user-facing auto-scheduling in ${s}`);
    }
  }
}
console.log('invite-me-to-serve ok');
