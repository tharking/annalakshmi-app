import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  asFamilySection, asShelterSection,
  parseFamilyDetailLink, parseShelterDetailLink,
} from '../src/utils/detailLink.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Deep links: query + path sections, native + web.
assert.deepEqual(
  parseFamilyDetailLink('annalakshmi://family/fam-1?section=history'),
  { familyId: 'fam-1', section: 'history' });
assert.deepEqual(
  parseFamilyDetailLink('https://web.example/family/fam-1/members'),
  { familyId: 'fam-1', section: 'members' });
assert.deepEqual(
  parseShelterDetailLink('annalakshmi://shelter/sh-1?section=signups'),
  { shelterId: 'sh-1', section: 'signups' });
assert.deepEqual(
  parseShelterDetailLink('https://web.example/shelter/sh-1/menus'),
  { shelterId: 'sh-1', section: 'menus' });
assert.equal(asFamilySection('bogus'), undefined);
assert.equal(asShelterSection('volunteers'), 'rotation');
// Invite + public signup links are NOT detail links.
assert.equal(parseFamilyDetailLink('annalakshmi://invite/family/tok'),
  null);
assert.equal(
  parseFamilyDetailLink('https://web.example/invite/family/tok'), null);
assert.equal(
  parseShelterDetailLink('https://web.example/signup/sewa/porchlight'),
  null);
assert.equal(parseFamilyDetailLink('annalakshmi://invite/tok'), null);

const nav = read('src/navigation/index.tsx');
for (const route of ['FamilyDetail', 'FamilySection',
  'ShelterDetail', 'ShelterSection']) {
  assert.ok(nav.includes(`name="${route}"`), `route ${route}`);
}
assert.ok(nav.includes('pendingFamilyDetail'), 'family link routing');
assert.ok(nav.includes('pendingShelterDetail'), 'shelter link routing');
assert.ok(nav.includes("FamilyDetail: 'family/:familyId/:section?'"),
  'family linking path');
assert.ok(nav.includes("ShelterDetail: 'shelter/:shelterId/:section?'"),
  'shelter linking path');

const detail = read('src/screens/FamilyShelterDetailScreens.tsx');
for (const label of ['Family members', 'Family details',
  'Shelters we serve', 'Auto-scheduling', 'Service history',
  'Invites', 'Notifications & privacy', 'Address & notes',
  'Upcoming Signups', 'Past service & pics',
  'Volunteers in rotation', 'Shelter menus', 'Edit shelter']) {
  assert.ok(detail.includes(label), `landing row ${label}`);
}
// The detail shortcuts must support the same planning fields as Signups.
assert.ok(detail.includes('start_time: newTime.trim()'));
assert.ok(detail.includes('plans[row.offer_id]'));
assert.ok(detail.includes("row.role === 'delivery' ? undefined"));
assert.ok(detail.includes('meals_pledged: Number(meals)'));
assert.ok(detail.includes('people_attending: Number(people)'));

// Deleted concepts stay deleted in the new pages.
for (const banned of ['asks to serve', 'Ask to serve',
  'main shelter', 'primary shelter', 'cook together',
  'cook-together']) {
  assert.ok(!detail.toLowerCase().includes(banned.toLowerCase()),
    `no ${banned}`);
}
// Organizer access never changes from a family page.
assert.ok(detail.includes('Manage, Setup'), 'access in Setup only');
assert.ok(detail.includes('can_merge_remove_delete'), 'overflow gated');
assert.ok(detail.includes('notifications_privacy'),
  'privacy own-family only');

const links = read('src/components/EntityLinks.tsx');
assert.ok(links.includes('export function FamilyLink'), 'FamilyLink');
assert.ok(links.includes('export function ShelterLink'), 'ShelterLink');

// Existing doors reroute to the landings.
const issues = read('src/screens/ShelterIssuesScreen.tsx');
assert.ok(issues.includes("navigate('ShelterDetail'"),
  'ShelterIssues opens Shelter details');
assert.ok(!issues.includes("navigate('ShelterManage'"),
  'ShelterIssues no ShelterManage');
const volunteers = read('src/screens/VolunteerScreens.tsx');
assert.ok(volunteers.includes('<ShelterLink'),
  'My shelters opens Shelter details');
const role = read('src/screens/RoleScreens.tsx');
assert.ok(role.includes("'FamilyDetail', { familyId: fid }"),
  'Volunteers opens Family details');
const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes("section: 'members'"), 'Profile members section');
assert.ok(main.includes("section: 'notifications'"),
  'Profile privacy section');
assert.ok(main.includes('<ShelterLink'), 'card shelter link');
assert.ok(main.includes('familyId: s.cook_family?.id'),
  'card host tile link');
const feed = read('src/components/SewaFeed.tsx');
assert.ok(feed.includes('event.actor?.family_id'), 'feed actor link');
assert.ok(feed.includes('comment.author.family_id'),
  'feed comment link');
assert.ok(feed.includes('signup.shelter_id'), 'feed shelter link');
const signup = read('src/screens/SignupDetailScreens.tsx');
assert.ok(signup.includes('<FamilyLink'), 'signup people links');
assert.ok(signup.includes('<ShelterLink'), 'signup shelter links');
const home = read('src/screens/HomeScreens.tsx');
assert.ok(home.includes('<ShelterLink'), 'home shelter links');
assert.ok(home.includes('<FamilyLink'), 'home family links');
const coord = read('src/screens/CoordinatorScreens.tsx');
assert.ok(coord.includes('<FamilyLink'), 'coordinator family links');
assert.ok(coord.includes('<ShelterLink'), 'coordinator shelter links');
const notif = read('src/screens/NotificationScreens.tsx');
assert.ok(notif.includes("route === 'family_detail'"),
  'inbox family route');
assert.ok(notif.includes("route === 'shelter_detail'"),
  'inbox shelter route');

console.log('family-shelter-details: ok');
