import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  matchingMonthTarget, monthKeyOf, skipsMonth, stepCalendarMonth,
} from '../src/utils/signupMonths.ts';

const months = ['2026-09', '2026-11', '2027-01'];
assert.equal(monthKeyOf({ y: 2026, m: 10 }), '2026-11');
assert.deepEqual(
  matchingMonthTarget(months, { y: 2026, m: 10 }, -1),
  { y: 2026, m: 8 });
assert.deepEqual(
  matchingMonthTarget(months, { y: 2026, m: 10 }, 1),
  { y: 2027, m: 0 });
// Current month unmatched (filter change / Today): nearest either way.
assert.deepEqual(
  matchingMonthTarget(months, { y: 2026, m: 9 }, -1),
  { y: 2026, m: 8 });
assert.deepEqual(
  matchingMonthTarget(months, { y: 2026, m: 9 }, 1),
  { y: 2026, m: 10 });
// Ends disable.
assert.equal(matchingMonthTarget(months, { y: 2026, m: 8 }, -1), null);
assert.equal(matchingMonthTarget(months, { y: 2027, m: 0 }, 1), null);
// Kamal's case: Sep, Mine, nothing Sep-Nov, next lands Dec.
assert.deepEqual(
  matchingMonthTarget(['2026-08', '2026-12'], { y: 2026, m: 8 }, 1),
  { y: 2026, m: 11 });
assert.equal(skipsMonth({ y: 2026, m: 10 }, { y: 2026, m: 8 }), true);
assert.equal(skipsMonth({ y: 2026, m: 10 }, { y: 2026, m: 9 }), false);
assert.deepEqual(stepCalendarMonth({ y: 2026, m: 11 }, 1),
  { y: 2027, m: 0 });

// Home regression guards (#79): no duplicate menu widget, no menu
// needing-help, history link lands Mine on last Signup month.
const home = readFileSync(
  new URL('../src/screens/HomeScreens.tsx', import.meta.url), 'utf8');
assert.ok(!home.includes('title="Menu planning"'));
assert.ok(!home.includes("'Needs menu'"));
assert.ok(!home.includes('Cook with other hosts'));
assert.ok(home.includes('See your Signups'));
assert.ok(home.includes("sundays(navigation, 'mine', undefined,"));
assert.ok(home.includes('last_signup_date'));
const main = readFileSync(
  new URL('../src/screens/MainScreens.tsx', import.meta.url), 'utf8');
assert.ok(main.includes('api.shiftMonths'));
assert.ok(main.includes('arrows skip months with no match'));
assert.ok(main.includes('accessibilityState={{ disabled: prevDisabled }}'));
// Tap while months load queues instead of dead arrow / Oct step.
assert.ok(main.includes('setPendingStep(delta)'));
assert.ok(main.includes('contributor_family_ids'));
console.log('signup months tests passed');
