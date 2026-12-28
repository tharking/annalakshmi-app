import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// PR #188 behaviours kept by the unified page (Dec 28 2026):
// pending/declined expand, remind-all, next-up auto candidates,
// lookup override for declined/expired, role-intent invites.
const coord = readFileSync(new URL('../src/screens/CoordinatorScreens.tsx', import.meta.url), 'utf8');
const page = coord.slice(coord.indexOf('export function ShiftManageScreen'));
for (const t of ['Remind all pending', 'Next up',
  'declined/expired earlier', 'Withdraw invite'])
  assert.ok(page.includes(t), t);
// No pending-asks expander on the assign page.
assert.ok(!page.includes('asking to serve'));
assert.ok(!page.includes('ApplicationCard'));
assert.ok(!page.includes('pendingAsks'));
assert.ok(!page.includes('Offered, waiting for a reply'));
assert.ok(!page.includes('InviteFamiliesCard'));
assert.ok(!page.includes("row.source ? ` · ${row.source}`"));
const client = readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8');
assert.ok(client.includes('override_terminal'));
assert.ok(client.includes('invites/remind/'));
console.log('assign redesign ok');
