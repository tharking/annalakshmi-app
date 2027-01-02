import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  feedPersonName, mergeFeedPage, relativeTime, shelterIssueGroup,
  toggleHeart,
} from '../src/utils/feedLogic.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Cursor pages never duplicate a card; existing rows win so an
// optimistic heart is not overwritten by an overlapping page.
const first = [{ id: 1, hearted_by_me: true }, { id: 2 }];
assert.deepEqual(
  mergeFeedPage(first, [{ id: 2 }, { id: '3' }, { id: 1 }]),
  [{ id: 1, hearted_by_me: true }, { id: 2 }, { id: '3' }]);
assert.equal(mergeFeedPage(first, [{ id: 1 }]), first);

// Heart toggle flips and moves the count, floored at zero;
// toggling again is the rollback.
const hearted = toggleHeart({ heart_count: 2, hearted_by_me: false });
assert.deepEqual(hearted, { heart_count: 3, hearted_by_me: true });
assert.deepEqual(toggleHeart(hearted),
  { heart_count: 2, hearted_by_me: false });
assert.equal(
  toggleHeart({ heart_count: 0, hearted_by_me: true }).heart_count, 0);

const now = new Date('2026-12-28T12:00:00').getTime();
assert.equal(relativeTime('2026-12-28T11:59:30', now), 'just now');
assert.equal(relativeTime('2026-12-28T11:55:00', now), '5m ago');
assert.equal(relativeTime('2026-12-28T09:00:00', now), '3h ago');
assert.equal(relativeTime('2026-12-26T12:00:00', now), '2d ago');
assert.equal(relativeTime('2026-12-28T13:00:00', now), 'just now');
assert.equal(relativeTime('not-a-date', now), '');

assert.equal(feedPersonName({ name: 'Priya', family_name: 'Sharma' }),
  'Priya');
assert.equal(feedPersonName({ family_name: 'Sharma family' }),
  'Sharma family');
assert.equal(feedPersonName(null), 'Sewa family');

// Shelter groups: closed wins, any issue needs attention.
assert.equal(shelterIssueGroup(false, 3), 'closed');
assert.equal(shelterIssueGroup(true, 1), 'attention');
assert.equal(shelterIssueGroup(true, 0), 'on_track');
assert.equal(shelterIssueGroup(undefined, 0), 'on_track');

// Home: feed once below history/actions for actual roles only;
// no recent service, no shelter list; shelters tiles go to issues.
const home = read('src/screens/HomeScreens.tsx');
assert.equal(home.split('<SewaFeed ref').length - 1, 1);
assert.ok(home.includes('currentRoles.length > 0'));
assert.ok(!home.includes('Recent service'));
assert.ok(!home.includes('LeadOrganizerSection'));
assert.ok(!home.includes('ShelterOrganizerCard'));
assert.equal(
  home.split("navigation.navigate('ShelterIssues')").length - 1, 2);
assert.ok(home.indexOf('<VolunteerSection')
  < home.indexOf('<SewaFeed ref'));
assert.ok(home.includes('onEndReached={() => feedRef.current?.loadMore()}'));
assert.ok(home.includes('setFeedRefreshKey'));

// Feed component: cursor pagination, dedupe, stale guard,
// optimistic heart with rollback, hide/delete gates, plain avatar.
const feed = read('src/components/SewaFeed.tsx');
for (const needle of [
  'api.feed(slug, null, shiftId ? 3 : 10, shiftId)', 'api.feed(slug, pageCursor, 10, shiftId)', 'mergeFeedPage',
  'seq.current !== mySeq', 'toggleHeart(event)',
  'onChange(original)', 'event.can_delete', 'event.can_comment',
  'event.can_heart', 'comment.can_delete', 'PlainAvatar',
  "title={moreError ? 'Try loading more again' : 'Load more'}",
  'all caught up', 'View Signup', 'signup.shift_id',
  'openSignup',
]) assert.ok(feed.includes(needle), `SewaFeed missing ${needle}`);
assert.ok(!feed.includes('ProfileCharacterAvatar'));
assert.ok(!feed.includes('FamilyAvatar'));
assert.ok(feed.includes('api.deleteFeedEvent(slug, event.id)'));
assert.ok(!feed.includes('hideFeedEvent'));

// Detail: full hearts/comments pagination, composer, delete.
const detail = read('src/screens/SewaFeedScreens.tsx');
for (const needle of [
  'api.feedEvent', 'api.feedHearts', 'api.feedComments',
  'api.addFeedComment', 'api.deleteFeedComment',
  'Load more hearts', 'Load more comments', 'Post comment',
  'focusComposer',
]) assert.ok(detail.includes(needle), `detail missing ${needle}`);

// API client covers the whole backend contract.
const client = read('src/api/client.ts');
for (const needle of [
  '/feed/', '/heart/', '/hearts/', '/comments/', 'deleteFeedEvent',
  "method: 'PUT'", 'page_size: pageSize',
]) assert.ok(client.includes(needle), `client missing ${needle}`);

// Exact Signup landing: shiftId clears filters, fetches the card,
// expands/highlights it.
const main = read('src/screens/MainScreens.tsx');
for (const needle of [
  'route?.params?.shiftId', 'setNeedsSel([]); setMineSel([])',
  'api.shift(targetShiftId)', 'highlighted={isTarget(s)}',
  '`From ${route.params.from}`', 'scrollToOffset',
]) assert.ok(main.includes(needle), `MainScreens missing ${needle}`);

// Manage: one Shelters queue row for every organizer scope, no
// duplicate tiles; bottom shelter list gone.
const role = read('src/screens/RoleScreens.tsx');
assert.equal(role.split('title="Shelters"').length - 1, 1);
assert.ok(role.includes("onPress={() => navigation.navigate('ShelterIssues')}"));
assert.ok(!role.includes('StatTiles'));
assert.ok(!role.includes('Closed shelters'));
assert.ok(!role.includes('No shelters to manage'));

// Shelter issues: merged sources, groups, exact destinations,
// address missing, add shelter for supervisors, card to manage.
const issues = read('src/screens/ShelterIssuesScreen.tsx');
for (const needle of [
  'api.shelters(slug, true)', 'api.homeSummary(slug)',
  'Needs attention', 'On track', 'Closed',
  'Address missing — Add address',
  'openSignup', "'invites'", "'RecognitionQueue'",
  'Add a shelter', 'isSupervisor', "'ShelterDetail'",
  'No organizer yet — Add organizer',
]) assert.ok(issues.includes(needle), `issues missing ${needle}`);

assert.ok(!issues.includes('asks to serve'));
assert.ok(!issues.includes('applications_pending'));
assert.ok(!issues.includes('pending_join_requests'));

// Navigation + Screen infinite-scroll hook.
const navTypes = read('src/navigation/types.ts');
assert.ok(navTypes.includes('SewaFeedDetail'));
assert.ok(navTypes.includes('ShelterIssues'));
assert.ok(navTypes.includes('shiftId?: string'));
const ui = read('src/components/ui.tsx');
assert.ok(ui.includes('onEndReached'));
assert.ok(ui.includes('scrollToOffset'));
assert.ok(!issues.includes('PartyDetail'), 'no party detail');
console.log('sewa feed tests passed');
