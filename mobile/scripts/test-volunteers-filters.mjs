import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8');
const role = read('../src/screens/RoleScreens.tsx');
const home = read('../src/screens/HomeScreens.tsx');
const notif = read('../src/screens/NotificationScreens.tsx');
const nav = read('../src/navigation/index.tsx');
const types = read('../src/navigation/types.ts');
// Cleanup queues are filters on the one Volunteers list.
for (const f of ['same_phone','matched_check','possible_duplicates',
  'no_phone','welcome_waiting','welcome_stop','marked_cleanup'])
  assert.ok(types.includes(`'${f}'`), f);
for (const card of ['DuplicateReviewCard','ClaimEventCard','WelcomeBatchCard'])
  assert.ok(role.includes(card), card);
assert.ok(role.includes('SUPERVISOR_FILTERS'));
assert.ok(role.includes('runWelcomeBulk'));
assert.ok(role.includes('api.familyMerge'));
assert.ok(role.includes('api.orphanCleanup'));
// Old standalone cleanup screens/routes are gone.
for (const gone of ['FamilyCleanup','WhatsAppTrialBatches',
  'DuplicateReviews','ClaimEvents']) {
  assert.ok(!nav.includes(`name="${gone}"`), gone);
  assert.ok(!role.includes(`navigate('${gone}')`), gone);
}
// Setup = program settings, channels, Import past meals only.
const setup = role.slice(role.indexOf('export function SetupHubScreen'),
  role.indexOf('export function ShelterEditScreen'));
for (const t of ['Program settings','WhatsApp / Facebook / Instagram',
  'Import past meals'])
  assert.ok(setup.includes(`title="${t}"`), t);
for (const t of ['Family cleanup','Welcome messages',
  'Same phone number twice','Matched records'])
  assert.ok(!setup.includes(`title="${t}"`), t);
// Alerts land on Volunteers filtered, like Signups alerts.
for (const f of ['same_phone','matched_check','auto_requested',
  'welcome_waiting','needs_name','inactive'])
  assert.ok(home.includes(`filter: '${f}'`), f);
assert.ok(notif.includes("route === 'volunteers'"));
// Manage Volunteers badge carries the cleanup queues; Setup none.
const manage = role.slice(role.indexOf('export function ManageHubScreen'),
  role.indexOf('export function SetupHubScreen'));
assert.ok(manage.includes('att?.duplicate_reviews_open'));
assert.ok(manage.includes('att?.welcome_waiting'));
console.log('volunteers filters tests passed');
