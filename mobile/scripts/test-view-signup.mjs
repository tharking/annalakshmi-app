import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { openSignup } from '../src/utils/openSignup.ts';
import { groupOffers, mergePastHistory } from '../src/utils/historyGroups.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Helper: exact card params, no-op without an id.
const calls = [];
const nav = { navigate: (...args) => calls.push(args) };
openSignup(nav, 42, 'menu');
assert.equal(calls[0][0], 'SignupDetail');
assert.equal(calls[0][1].shiftId, '42');
assert.equal(calls[0][1].section, 'menu');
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
  'src/components/SewaFeed.tsx': ["'SignupDetail'", 'signup.shift_id'],
  'src/screens/NotificationScreens.tsx': ["route === 'signup_detail'"],
  'src/screens/HomeScreens.tsx': ["'SignupDetail'", "'CompleteSignup'"],
  'src/screens/VolunteerScreens.tsx': ['HistorySignupCard', 'row.shiftId'],
  'src/screens/RoleScreens.tsx': ['HistorySignupCard', 'group.shiftId'],
  'src/components/HistorySignupCard.tsx': ["'SignupDetail'", 'View Signup details'],
  'src/screens/ShelterIssuesScreen.tsx': ['firstMenu.shift_id'],
  'src/screens/InviteLinkScreens.tsx': ['View this Signup', 'alt.shift_id'],
  'src/screens/CoordinatorScreens.tsx': [
    'openSignup(navigation, shift.id'],
  'src/screens/MainScreens.tsx': ['View Signup details'],
})) {
  const text = read(file);
  for (const needle of needles) {
    assert.ok(text.includes(needle), `${file} missing ${needle}`);
  }
}
console.log('view-signup ok');
