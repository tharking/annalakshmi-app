import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const coord = readFileSync(new URL('../src/screens/CoordinatorScreens.tsx', import.meta.url), 'utf8');
const manage = coord.slice(coord.indexOf('function RoleCoverageCard'));
for (const t of ['Who is covering each role?', 'See who is pending / declined',
  'Remind all pending', 'Next up for auto-scheduling',
  'Look up a family to add', 'declined/expired earlier',
  'Invite more families', 'Assign directly',
  'Share an invite link instead'])
  assert.ok(manage.includes(t), t);
// Old confusing stack is gone from the assign page.
assert.ok(!manage.includes('Offered, waiting for a reply'));
assert.ok(!manage.includes('InviteFamiliesCard'));
assert.ok(!manage.includes("row.source ? ` · ${row.source}`"));
// Role-intent invites + explicit lookup override reach the API.
assert.ok(manage.includes('override'));
const client = readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8');
assert.ok(client.includes('override_terminal'));
assert.ok(client.includes('invites/remind/'));
console.log('assign redesign ok');
