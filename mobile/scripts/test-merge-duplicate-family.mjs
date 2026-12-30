// Merge duplicate family: sole-adult FindYourFamilyCard variant
// in Family profile, established-family organizer-help line, and
// the organizer merge search picker (no pasted family id).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');
const join = read('src/components/FamilyJoin.tsx');
const profile = read('src/screens/VolunteerScreens.tsx');
const detail = read('src/screens/FamilyShelterDetailScreens.tsx');
const role = read('src/screens/RoleScreens.tsx');

// Duplicate variant copy: hours/Signups combine, record goes away.
assert.ok(join.includes("variant?: 'join' | 'duplicate'"),
  'duplicate variant prop');
assert.ok(join.includes("'Duplicate family?'"), 'duplicate heading');
assert.ok(join.includes('your hours and '), 'hours combine copy');
assert.ok(join.includes('Signups combine with theirs'),
  'Signups combine copy');
assert.ok(join.includes('ask an organizer for help'),
  'duplicate no-result/declined organizer help');
// Approver confirm: combine + irreversible.
assert.ok(join.includes('Their hours and Signups combine with'),
  'approve confirm combine copy');
assert.ok(join.includes('cannot be undone'),
  'approve confirm irreversible');

// Family profile: sole adult login determined from members
// (adult + phone, children/adults without a number do not block).
assert.ok(profile.includes('otherAdultLogins'), 'other adult logins');
assert.ok(profile.includes('!m.is_minor'), 'minors do not block');
assert.ok(profile.includes('m.phone?.trim()'),
  'adult without a number does not block');
assert.ok(profile.includes('isSoleAdultLogin'), 'sole adult login');
assert.ok(profile.includes('<FindYourFamilyCard variant="duplicate"'),
  'duplicate card in Family profile');
// Established family: organizer-help line, no self-serve merge.
assert.ok(profile.includes('isEstablishedFamily'), 'established check');
assert.ok(profile.includes(
  'cannot be combined by one person asking'),
  'established explanation');
assert.ok(profile.includes(
  'ask an organizer for help'), 'established organizer help');

// Organizer merge: search picker replaces paste-a-UUID.
assert.ok(!detail.includes('mergeTargetId'), 'no pasted id state');
assert.ok(!detail.includes('Paste the duplicate'), 'no paste copy');
assert.ok(!detail.includes('Duplicate family id'), 'no id field');
assert.ok(detail.includes('api.searchFamilies(mergeQuery.trim())'),
  'existing searchFamilies picker');
assert.ok(detail.includes(
  'String(r.id) !== String(familyId)'), 'exclude self');
assert.ok(detail.includes('adult_first_names'), 'show adults');
assert.ok(detail.includes('Adults: '), 'adults label');
// Confirm copy in both organizer merge surfaces.
for (const src of [detail, role]) {
  assert.ok(src.includes('Hours, Signups'), 'confirm hours/Signups');
  assert.ok(src.includes('cannot be undone'),
    'confirm irreversible');
}

console.log('merge-duplicate-family: ok');
