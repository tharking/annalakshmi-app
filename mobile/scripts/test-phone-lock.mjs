// Issue #143: a member with a login sees their sign-in number locked
// in Manage > Volunteer > Edit family member, with the verified
// phone-change path explained up front. A member with no login yet
// keeps an editable number so a wrong record can be corrected.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(
  new URL('../src/screens/RoleScreens.tsx', import.meta.url), 'utf8');

for (const expected of [
  'const phoneLocked = Boolean(editingMemberRecord?.has_login);',
  'name="lock-closed"',
  'Signs in with this number',
  'It cannot be changed here.',
  'Change phone number (WhatsApp verified)',
  'Save name / other details',
  'No login yet',
  'Correcting a wrong number is fine.',
  'claim this family record',
  'A number that already has a login is still refused.',
  'phone: lockedMember?.phone ?? memberForm.phone.trim(),',
  'disabled={phoneLocked}',
]) {
  assert.ok(src.includes(expected), `missing phone-lock UX: ${expected}`);
}

assert.ok(
  src.indexOf('phoneLocked ? (')
    < src.indexOf('label="Mobile / WhatsApp number (optional)"'),
  'locked field must replace the editable phone field');
console.log('phone-lock tests passed');
