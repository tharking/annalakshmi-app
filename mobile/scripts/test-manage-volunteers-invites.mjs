import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8');
const role = read('../src/screens/RoleScreens.tsx');
const family = read('../src/screens/FamilyShelterDetailScreens.tsx');
const types = read('../src/navigation/types.ts');
const client = read('../src/api/client.ts');
for (const f of ['no_signup_or_invite', 'auto_off'])
  assert.ok(types.includes(`'${f}'`), f);
for (const t of ['No Signup or invite yet', 'Volunteer invitations off',
  'Select families', 'Select all', 'These families agreed to volunteer invitations',
  'Turn on invitations (', 'Remove from program (',
  'pending_invite_count', 'invitationsOffReason', 'STOP / left',
  'No shelter', 'bulkTurnOnInvitations', 'bulkRemoveMembers'])
  assert.ok(role.includes(t), t);
assert.ok(client.includes('members/bulk-invitations/'));
assert.ok(client.includes('members/bulk-remove/'));
assert.ok(client.includes('attested: true'));
// Family detail organizer actions visible on landing, attestation single.
for (const t of ['Organizer actions',
  'This family agreed to volunteer invitations',
  'Remove family from program', 'No Signup or invite yet'])
  assert.ok(family.includes(t), t);
console.log('manage volunteers invites tests passed');
