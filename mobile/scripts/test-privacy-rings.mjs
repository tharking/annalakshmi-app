// 3-ring privacy (Kamal, Dec 31 2026; docs/privacy.md):
// Volunteers / Signup team & family / Organizers, nameless
// teaser before sign-in, one control screen with preview.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

const volunteer = read('src/screens/VolunteerScreens.tsx');
for (const s of [
  'Who can see my information',
  'Preview as…',
  'hide_profile_picture',
  'My phone: organizers only',
  'My picture: initials only',
  'Nothing personal is visible before sign-in',
]) assert.ok(volunteer.includes(s), `privacy screen ${s}`);

const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('Who can see my information'), 'profile row');
assert.ok(
  main.includes("Joining shares your phone number with this Signup's"),
  'join disclosure');
assert.ok(main.includes('pending_invite_count'), 'pending count');

const invite = read('src/screens/InviteLinkScreens.tsx');
assert.ok(!invite.includes('Hosted by'), 'teaser shows no host name');
assert.ok(
  invite.includes('Sign in to see details and join.'),
  'teaser sign-in prompt');

const detail = read('src/screens/FamilyShelterDetailScreens.tsx');
assert.ok(
  detail.includes('Drop-off instructions (Signup team only)'),
  'shelter dropoff ring 2 field');
assert.ok(detail.includes('hide_profile_picture'), 'picture choice');
console.log('privacy-rings ok');
