import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  firstMatchingMonth, matchingMonthTarget, monthKeyOf, skipsMonth,
  stepCalendarMonth,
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
// Assign families: first month with a match at/after now, so a
// late-December tap with no December needs left lands January,
// while a December need keeps the landing in December.
assert.deepEqual(
  firstMatchingMonth(['2026-11', '2027-01', '2027-02'],
    { y: 2026, m: 11 }),
  { y: 2027, m: 0 });
assert.deepEqual(
  firstMatchingMonth(['2026-12', '2027-01'], { y: 2026, m: 11 }),
  { y: 2026, m: 11 });
assert.equal(
  firstMatchingMonth(['2026-11'], { y: 2026, m: 11 }), null);
assert.equal(firstMatchingMonth([], { y: 2026, m: 11 }), null);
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
// Month-change loading (Kamal): previous month data must never
// render as the new month's empty state; a progress indicator
// shows until the fetched payload matches the shown month.
assert.ok(main.includes('monthKey,\n      shifts:'));
assert.ok(main.includes('const bundleStale = !data || data.monthKey !== monthKey;'));
assert.ok(main.includes('Boolean(firstMatchPending) || bundle.loading'));
assert.ok(main.includes('Loading Signups for '));
assert.ok(main.includes('{!showListLoading && !bundle.error ? ('));
assert.ok(!main.includes('{bundle.loading ? <Loading />'));
assert.ok(main.includes('Updating matching months'));
const ui = readFileSync(
  new URL('../src/components/ui.tsx', import.meta.url), 'utf8');
assert.ok(ui.includes('accessibilityRole="progressbar"'));
// Assign families (Kamal): only upcoming needs host/delivery,
// never the broader needs preset (menu/pics/ready). Past/upcoming
// is its own filter section, in list, chips, sheet, and months.
assert.ok(home.includes(
  "sundays(navigation, 'open', undefined,\n"
  + "                    undefined, { when: 'upcoming',\n"
  + "                      firstMatch: true })"));
// First-match landing resolves from matching months and shows a
// progress indicator instead of the current month meanwhile.
assert.ok(main.includes('firstMatchingMonth('));
assert.ok(main.includes('route.params.firstMatch\n        ? firstMatchKeyFor(p.needs'));
assert.ok(main.includes("monthsKey.split('|').slice(1).join('|')"));
assert.ok(main.includes(
  'Finding the first month with Signups needing a family'));
assert.ok(main.includes(
  'const showListLoading = Boolean(firstMatchPending) || bundle.loading'));
assert.ok(main.includes("['upcoming', 'Upcoming']"));
assert.ok(main.includes("['past', 'Past']"));
assert.ok(main.includes("{sectionLabel('When')}"));
assert.ok(main.includes('when: whenSel.join'));
assert.ok(main.includes('whenPred(String(s.date), k)'));
console.log('signup months tests passed');
