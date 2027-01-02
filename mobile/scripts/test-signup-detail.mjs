import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  asSignupSection, parseSignupDetailLink,
} from '../src/utils/signupDetailLink.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Exact action deep links, native + web; unknown section -> overview.
assert.deepEqual(
  parseSignupDetailLink('annalakshmi://signup-detail/abc-1/menu'),
  { shiftId: 'abc-1', section: 'menu' });
assert.deepEqual(
  parseSignupDetailLink(
    'https://web.example/signup-detail/abc-1?section=photos'),
  { shiftId: 'abc-1', section: 'photos' });
assert.deepEqual(parseSignupDetailLink('annalakshmi://signup-detail/9'),
  { shiftId: '9', section: undefined });
assert.equal(asSignupSection('bogus'), undefined);
// Public signup + generic invite links are NOT detail links.
assert.equal(parseSignupDetailLink('annalakshmi://invite/tok'), null);
assert.equal(
  parseSignupDetailLink('https://web.example/signup/sewa/porchlight'),
  null);

const nav = read('src/navigation/index.tsx');
for (const route of ['SignupDetail', 'SignupPeople', 'SignupDelivery',
  'SignupContributions']) {
  assert.ok(nav.includes(`name="${route}"`), `route ${route}`);
}
assert.ok(nav.includes('pendingSignupDetail'), 'captured link routing');

const detail = read('src/screens/SignupDetailScreens.tsx')
  + read('src/components/SignupRows.tsx');
for (const label of ['People & roles', 'Shelters',
  'Menu & supplies', 'Cooking', 'Delivery', 'Pics', 'Wrap up']) {
  assert.ok(detail.includes(label), `landing row ${label}`);
}
// Section opens subpage on top of landing (back returns to landing).
assert.ok(detail.includes("target === 'photos'"), 'photos subpage');
assert.ok(detail.includes("target === 'post'"), 'post subpage');

// Every entry point lands exact, not a filtered list guess.
const home = read('src/screens/HomeScreens.tsx');
assert.ok(home.includes("'wrapup'"),
  'home waiting card opens Wrap up on the detail');
assert.ok(home.includes("'menu'"), 'home menu exact');
assert.ok(!home.includes('Reply in Signups'), 'offers exact rows');
const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('View Signup details'), 'card opens landing');
assert.ok(main.includes("'post'"), 'card post exact');
const invite = read('src/screens/InviteLinkScreens.tsx');
assert.ok(invite.includes('View this Signup'), 'redeem lands exact');
assert.ok(!invite.includes('See my Signups'), 'no list landing');
const history = read('src/utils/historyGroups.ts');
assert.ok(history.includes('shiftId'), 'history rows carry shift id');
const notif = read('src/screens/NotificationScreens.tsx');
assert.ok(notif.includes("route === 'signup_detail'"),
  'inbox/push exact route');

console.log('signup-detail: ok');
