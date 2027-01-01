import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  nextFreeSunday, signupDateError, signupDateHint,
} from '../src/utils/format.ts';

const friday = new Date(2027, 0, 1, 23, 30); // Late evening, local time.

// Suggested date: the next Sunday after today without a Signup.
assert.equal(nextFreeSunday([], friday), '2027-01-03');
assert.equal(nextFreeSunday(['2027-01-03', '2027-01-10'], friday),
  '2027-01-17');
assert.equal(nextFreeSunday([], new Date(2027, 0, 3)), '2027-01-10');
// Across the March clock change.
assert.equal(nextFreeSunday(['2027-03-14'], new Date(2027, 2, 13)),
  '2027-03-21');

// Typed dates.
assert.equal(signupDateError(' 2027-01-01 ', friday), undefined);
assert.match(signupDateError('2026-12-31', friday), /has passed/);
for (const bad of ['', '01/03/2027', '2027-02-30', '2027-13-01']) {
  assert.match(signupDateError(bad, friday), /YYYY-MM-DD/, bad);
}
assert.doesNotMatch(signupDateHint('2027-01-03', friday), /usually/);
assert.match(signupDateHint('2027-01-08', friday), /usually on Sundays/);
assert.equal(signupDateHint('2026-12-27', friday), undefined);

// Both Add a Signup forms use the same checks.
for (const screen of ['MainScreens', 'FamilyShelterDetailScreens']) {
  const source = readFileSync(
    new URL(`../src/screens/${screen}.tsx`, import.meta.url), 'utf8');
  assert.ok(source.includes('signupDateError('), `${screen} checks`);
  assert.ok(source.includes('signupDateHint('), `${screen} hint`);
}

console.log('signup date tests: all assertions passed');
