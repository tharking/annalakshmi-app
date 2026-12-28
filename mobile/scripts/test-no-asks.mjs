import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// "Asks to serve" approval legacy is gone from mobile: no ask
// surfaces, counts, or approve/reject/withdraw client calls.
// Family-join approval, substitute confirmation, and invite
// accept are different flows and stay.
const files = {
  home: read('src/screens/HomeScreens.tsx'),
  coord: read('src/screens/CoordinatorScreens.tsx'),
  main: read('src/screens/MainScreens.tsx'),
  issues: read('src/screens/ShelterIssuesScreen.tsx'),
  volunteer: read('src/screens/VolunteerScreens.tsx'),
  role: read('src/screens/RoleScreens.tsx'),
  client: read('src/api/client.ts'),
  types: read('src/api/types.ts'),
  nav: read('src/navigation/types.ts'),
};
const forbidden = [
  'asked to serve', 'asks to serve', 'asking to serve',
  'applications_pending', 'pending_applications',
  'party_join_pending', 'join_requests_pending',
  'pending_join_requests', 'ApplicationCard',
  'ApplicationsSection', 'GuestAskForm', 'myApplications',
  'approveApplication', 'rejectApplication',
  'withdrawApplication', 'shiftApplications',
  'Send ask to host', 'Pending asks', 'waiting for organizer',
  'Families who asked', 'acceptJoinRequest',
  'declineJoinRequest', 'partyJoinRequests',
  'requestToJoinParty', 'withdrawJoinRequest',
  'Asked for auto-scheduling', 'family asked', 'joinPartyAsContributor',
  'cancelContributorSpot', 'PartyDetail', 'PartyOnlyCard',
  'families asked', 'future_signups',
];
for (const [name, text] of Object.entries(files)) {
  for (const needle of forbidden) {
    assert.ok(!text.includes(needle), `${name} still has ${needle}`);
  }
}
// Instant contributor join replaces the host-approval ask;
// cook-together party surface is folded into the Signup.
for (const needle of [
  'Join as contributor', 'isContributor', 'title="Assign family"',
]) assert.ok(files.main.includes(needle), `main missing ${needle}`);
assert.ok(!files.client.includes('joinPartyAsContributor'));
assert.ok(!files.volunteer.includes('JoinAsContributorForm'));
assert.ok(!files.volunteer.includes('Accept (shares your address)'));
// Rename only: requested auto-scheduling.
assert.ok(files.role.includes('Requested auto-scheduling'));
assert.ok(files.home.includes('families requested'));
// Kept flows: instant signup, invite accept, substitute
// confirm, family-join approval.
for (const needle of [
  'applyForShift', 'acceptOffer', 'confirmReplacement',
  'decideFamilyJoinRequest',
]) assert.ok(files.client.includes(needle), `client missing ${needle}`);
console.log('no-asks ok');
