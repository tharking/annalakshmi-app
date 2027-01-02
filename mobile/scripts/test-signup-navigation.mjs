import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import {
  asSignupSection, parseSignupDetailLink, SIGNUP_SECTIONS,
} from '../src/utils/signupDetailLink.ts';

// One destination, two tap depths (Kamal, Jan 1 2027): every
// Signup listing (Home, Feed, Signups, available/open, service
// history, shelter history/Signups, notifications) opens the
// Signup detail via openSignup; an action tap inside a listing
// (host/menu/shelter/delivery/pics/thank-you/complete/invite)
// opens detail + that section, so the action page sits on top
// of the detail and Back/Complete returns to the detail.
// This guard fails CI if a listing (or any non-detail/action
// screen) navigates directly to a Signup action screen.

const ACTION_SCREENS = [
  'SignupDetail', 'MenuSupplies', 'PhotoUpload', 'CompleteSignup',
  'ThankYouPostEditor', 'ShiftManage', 'SignupPeople',
  'SignupDelivery', 'SignupContributions',
];

// Direct navigates allowed only where the detail is already
// below in the stack (detail/action screens themselves), plus
// the two documented landings. Key: file -> screens.
const ALLOWED = {
  // Detail landing opens its action pages; People page (an
  // action page on top of detail) opens ShiftManage.
  'src/screens/SignupDetailScreens.tsx': ACTION_SCREENS,
  // Substitute card: direct only under its onDetail prop
  // (detail/People); listings route via openSignup. Asserted
  // below so the prop cannot leak onto a listing.
  'src/components/SubstituteCard.tsx': ['SignupPeople', 'ShiftManage'],
  // Thank-you editor (action page) -> Add pics, returnToPost.
  'src/components/ThankYouPostEditor.tsx': ['PhotoUpload'],
  // Captured deep link / push landing itself.
  'src/navigation/index.tsx': ['SignupDetail'],
  // Manual Signup creation replaces the form with the new
  // Signup's detail (Back must not return to the form).
  'src/screens/ManualSignupScreen.tsx': ['SignupDetail'],
  // The helper itself.
  'src/utils/openSignup.ts': ['SignupDetail'],
};

const srcRoot = new URL('../src/', import.meta.url);
const files = [];
const walk = (dir, prefix) => {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.isDirectory()) walk(new URL(`${rel}/`, srcRoot), rel);
    else if (/\.(ts|tsx)$/.test(entry.name)) files.push(rel);
  }
};
walk(srcRoot, '');

const direct = new RegExp(
  String.raw`\.(?:navigate|replace|push)\(\s*'(${ACTION_SCREENS.join('|')})'`,
  'g');
const violations = [];
for (const rel of files) {
  const file = `src/${rel}`;
  const text = readFileSync(new URL(rel, srcRoot), 'utf8');
  for (const match of text.matchAll(direct)) {
    if (!(ALLOWED[file] ?? []).includes(match[1])) {
      violations.push(`${file}: direct navigate to ${match[1]} `
        + '(use openSignup(navigation, shiftId, section?))');
    }
  }
}
assert.deepEqual(violations, [], violations.join('\n'));

// SubstituteCard onDetail only on detail/People, never listings.
const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');
assert.ok(read('src/screens/SignupDetailScreens.tsx')
  .includes('onDetail'), 'detail passes onDetail');
for (const listing of ['src/screens/HomeScreens.tsx',
  'src/screens/MainScreens.tsx']) {
  assert.ok(!read(listing).includes('onDetail'),
    `${listing} must not pass onDetail`);
}

// Sections: shelters/cooking/wrapup exist and detail maps them.
for (const section of ['shelters', 'cooking', 'wrapup', 'substitute']) {
  assert.ok(SIGNUP_SECTIONS.includes(section), `section ${section}`);
}
const detail = read('src/screens/SignupDetailScreens.tsx');
for (const needle of ["target === 'shelters'",
  "target === 'cooking'", "target === 'wrapup'",
  "navigation.navigate('CompleteSignup'",
  'section: undefined']) {
  assert.ok(detail.includes(needle), `detail mapping ${needle}`);
}

// Link naming an action -> detail + section (aliases included);
// legacy thank-you-post link never lands on the editor alone.
assert.equal(asSignupSection('host'), 'people');
assert.equal(asSignupSection('invite'), 'invites');
assert.equal(asSignupSection('pics'), 'photos');
assert.equal(asSignupSection('thankyou'), 'post');
assert.equal(asSignupSection('complete'), 'wrapup');
assert.equal(asSignupSection('shelter'), 'shelters');
assert.deepEqual(
  parseSignupDetailLink('https://web.example/thank-you-post/abc-1'),
  { shiftId: 'abc-1', section: 'post' });
assert.deepEqual(
  parseSignupDetailLink(
    'annalakshmi://signup-detail/abc-1?section=complete'),
  { shiftId: 'abc-1', section: 'wrapup' });
assert.ok(!read('src/navigation/index.tsx')
  .includes("ThankYouPostEditor: 'thank-you-post"),
  'no editor-alone linking path');

// Action completion returns to the detail below, not a listing.
for (const [file, needle] of Object.entries({
  'src/screens/CompleteSignupScreen.tsx': 'Back to Signup',
  'src/screens/VolunteerScreens.tsx': 'Back to this Signup',
})) {
  const text = read(file);
  assert.ok(text.includes(needle), `${file} ${needle}`);
  assert.ok(text.includes('navigation.canGoBack()'),
    `${file} pops to detail`);
}

console.log('signup-navigation ok');
