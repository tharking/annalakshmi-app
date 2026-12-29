import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Invite-history timeline: filters, source/role/reminders/outcome,
// family tap-through, auto-cancel event.
const history = read('src/components/InviteHistory.tsx');
for (const text of ['Invite history', "'All'", "'Pending'",
  "'Accepted'", "'Declined'", "'Expired'", 'FamilyLink',
  'inviteSourceLabel', 'reminders_sent', 'Auto-cancelled',
  'Accepted as', 'Took another date', 'Withdrawn']) {
  assert.ok(history.includes(text), `InviteHistory: ${text}`);
}

// Signup details: organizer history + grace-week actions +
// cancelled reason; volunteers get past/no-found copy.
const detail = read('src/screens/SignupDetailScreens.tsx');
for (const text of ['InviteHistory', 'past_unfilled',
  'Record service', 'Assign', 'cancel_reason_label',
  'No host found', 'No delivery found']) {
  assert.ok(detail.includes(text), `SignupDetail: ${text}`);
}

// Assign page: next-auto matches open role, history replaces the
// collapsed pending/declined line, grace-week assign.
const coord = read('src/screens/CoordinatorScreens.tsx');
for (const text of ['open_role_intent', 'InviteHistory',
  'graceAssign', 'Remind all pending']) {
  assert.ok(coord.includes(text), `Coordinator: ${text}`);
}
assert.ok(!coord.includes('pendingOpen'),
  'collapsed declined/expired line is gone');

// Family page history + shelter cancelled reason.
const family = read('src/screens/FamilyShelterDetailScreens.tsx');
assert.ok(family.includes('invites.history'), 'family history');
assert.ok(family.includes('cancel_reason_label'),
  'shelter cancelled reason');

// Signups list: past unfilled organizer-only, cancelled Past-only.
const main = read('src/screens/MainScreens.tsx');
for (const text of ['past_unfilled', 'cancel_reason_label',
  "whenSel.includes('past')", 'No host found']) {
  assert.ok(main.includes(text), `MainScreens: ${text}`);
}

console.log('auto-cancel invite-history checks passed');
