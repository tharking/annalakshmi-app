// Unified invite/assign (Dec 28 2026): one selection, Invite /
// Assign sticky bar, one-tap share link. Guards against the old
// six-card page (duplicate role chips / family lists, share
// form, Current assignment) creeping back.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { inviteShareBlurb } from '../src/utils/inviteShareBlurb.ts';

const coord = readFileSync(
  new URL('../src/screens/CoordinatorScreens.tsx', import.meta.url),
  'utf8');
const page = coord.slice(
  coord.indexOf('export function ShiftManageScreen'),
  coord.indexOf('function SignupExceptionsCard'));
assert.ok(page.length > 0, 'assign page found');

// Old skeleton is gone from the page.
for (const t of ['Current assignment', 'Who is covering each role?',
  'Invite more families', 'Share an invite link instead',
  'Assign directly', 'InviteLinksCard', 'Label (optional)',
  'Max uses', 'neighbourhood', 'neighborhood'])
  assert.ok(!page.includes(t), `page must not contain: ${t}`);

// Share form is gone from the app, not just hidden.
const inviteScreens = readFileSync(
  new URL('../src/screens/InviteLinkScreens.tsx', import.meta.url),
  'utf8');
for (const t of ['Label (optional)', 'Max uses', 'InviteLinksCard'])
  assert.ok(!inviteScreens.includes(t),
    `InviteLinkScreens must not contain: ${t}`);

// One flow: status chips, share, role once, select once, bar.
for (const t of ['Host · ', 'Delivery · ', 'Contributors ',
  'Share invitation link', 'Select families', 'Next up',
  'Include nearby shelters — ', 'Remind all pending',
  'declined/expired earlier', 'More options', 'Delete Signup',
  'Exceptions (cancel', 'Turn off shared link',
  'Pick 1 family to assign as ', 'Pick a role to assign',
  'Invite: family confirms. Assign: confirmed now'])
  assert.ok(page.includes(t), `page must contain: ${t}`);
assert.ok(page.includes('`Invite ${selected.size}`'),
  'sticky Invite N button');
assert.ok(page.includes('title="Assign"'), 'sticky Assign button');
assert.equal(page.split("['cook', 'Host']").length - 1, 1,
  'role chips rendered once');
assert.equal(page.split('Select families').length - 1, 1,
  'family selection rendered once');

// Share endpoint contract + existing revoke.
const client = readFileSync(
  new URL('../src/api/client.ts', import.meta.url), 'utf8');
assert.ok(client.includes('invite-links/share/'),
  'share create-or-reuse endpoint');
assert.ok(client.includes('invite-links/${linkId}/revoke/'),
  'revoke endpoint');
assert.ok(page.includes('shareShiftInviteLink'),
  'page uses one-tap share');
assert.ok(page.includes('override_terminal') || client.includes(
  'override_terminal'), 'lookup override reaches the API');

// Blurb builder: host open asks for a host (approved wording).
const base = {
  shelterName: 'Friends of Youth', date: '2027-01-03', meals: 35,
  url: 'https://example.test/invite/abc',
};
assert.equal(
  inviteShareBlurb({ ...base, hostOpen: true, deliveryOpen: true,
    contributorOpen: true }),
  'Namaste! We need a host family to cook 35 meals for '
  + 'Friends of Youth on Sunday, Jan 3, 2027. Can you help? '
  + 'Sign up as host, contributor, or delivery in Annalakshmi: '
  + 'https://example.test/invite/abc — Sewa Seattle');
// Delivery-only open asks for delivery, not a host.
assert.equal(
  inviteShareBlurb({ ...base, hostOpen: false, deliveryOpen: true,
    contributorOpen: true }),
  'Namaste! We need a delivery family to deliver 35 meals for '
  + 'Friends of Youth on Sunday, Jan 3, 2027. Can you help? '
  + 'Sign up as contributor or delivery in Annalakshmi: '
  + 'https://example.test/invite/abc — Sewa Seattle');
// Contributor-only and fully covered stay honest.
assert.ok(inviteShareBlurb({ ...base, hostOpen: false,
  deliveryOpen: false, contributorOpen: true })
  .includes('contributor families'));
assert.ok(inviteShareBlurb({ ...base, hostOpen: false,
  deliveryOpen: false, contributorOpen: false })
  .includes('are covered'));
console.log('assign unify ok');
