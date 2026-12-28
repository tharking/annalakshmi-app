import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { openSignup } from '../src/utils/openSignup.ts';
import { groupOffers, mergePastHistory } from '../src/utils/historyGroups.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Helper: exact card params, no-op without an id.
const calls = [];
const nav = { navigate: (...args) => calls.push(args) };
openSignup(nav, 42, '2027-01-03', 'Sewa Feed');
assert.deepEqual(calls[0][0], 'Tabs');
assert.equal(calls[0][1].screen, 'Shifts');
assert.equal(calls[0][1].params.shiftId, '42');
assert.equal(calls[0][1].params.date, '2027-01-03');
assert.equal(calls[0][1].params.from, 'Sewa Feed');
openSignup(nav, undefined);
assert.equal(calls.length, 1);

// History groups carry the primary Signup id for exact landing.
const groups = groupOffers([{
  id: 'o1', role: 'cook', status: 'completed',
  primary_shift_id: 's1',
  shift: { id: 's1', date: '2026-11-29', is_primary: true,
    shelter: { name: 'Porchlight' }, meals_needed: 60 },
}]);
assert.equal(groups[0].shiftId, 's1');
const merged = mergePastHistory([{
  id: 'o1', role: 'cook', status: 'completed',
  primary_shift_id: 's1',
  shift: { id: 's1', date: '2026-11-29', is_primary: true,
    shelter: { name: 'Porchlight' }, meals_needed: 60 },
}], []);
assert.equal(merged.served[0].shiftId, 's1');

// Every surface that names a Signup opens it exact.
for (const [file, needles] of Object.entries({
  'src/components/SewaFeed.tsx': ['openSignup(navigation, signup.shift_id'],
  'src/screens/NotificationScreens.tsx': ['params.shift_id', 'shiftId: String(params.shift_id)'],
  'src/screens/HomeScreens.tsx': [
    'openSignup(navigation, w.shift_id',
    'openSignup(navigation, o.shift_id',
    'next.shift_id, next.date',
    'openSignup(navigation, x.shift_id',
    'vol.history.last_signup_shift_id'],
  'src/screens/VolunteerScreens.tsx': [
    'openSignup(navigation, group.shiftId',
    'row.shiftId'],
  'src/screens/RoleScreens.tsx': [
    'openSignup(navigation, group.shiftId',
    'openSignup(navigation, row.shiftId'],
  'src/screens/ShelterIssuesScreen.tsx': ['firstMenu.shift_id'],
  'src/screens/InviteLinkScreens.tsx': [
    'openSignup(navigation, result.shift_id',
    'alt.shift_id'],
  'src/screens/CoordinatorScreens.tsx': [
    'openSignup(navigation, application.shift',
    'openSignup(navigation, shift.id'],
  'src/screens/MainScreens.tsx': [
    'Highlighted Signup', 'setTargetShiftId(String(shift.id))'],
})) {
  const text = read(file);
  for (const needle of needles) {
    assert.ok(text.includes(needle), `${file} missing ${needle}`);
  }
}
console.log('view-signup ok');
