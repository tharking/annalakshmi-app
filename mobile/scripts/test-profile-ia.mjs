import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const main = readFileSync(new URL('../src/screens/MainScreens.tsx', import.meta.url), 'utf8');
const role = readFileSync(new URL('../src/screens/RoleScreens.tsx', import.meta.url), 'utf8');
const notif = readFileSync(new URL('../src/screens/NotificationScreens.tsx', import.meta.url), 'utf8');
const pic = readFileSync(new URL('../src/components/ProfilePicture.tsx', import.meta.url), 'utf8');
const profile = main.slice(main.indexOf('export function ProfilePrivacyScreen'));
// One scroll, grouped rows; no segmented Family/Shelters/History.
for (const t of ['My family', 'My serving', 'My settings'])
  assert.ok(profile.includes(`<Eyebrow>${t}</Eyebrow>`), t);
assert.ok(!profile.includes('FilterRow'));
assert.ok(!profile.includes('ProgramSwitcher'));
assert.ok(!profile.includes('My upcoming Signups'));
// Volunteer view clean: no program/channel settings on Profile.
assert.ok(!profile.includes('ProgramSettings'));
assert.ok(!profile.includes('ChannelSettings'));
assert.ok(!profile.includes('actualIsSupervisor'));
// Compact header with view switch + multi-program chips only.
assert.ok(profile.includes('ProfilePictureCard compact'));
assert.ok(profile.includes('rolePrograms.length > 1'));
assert.ok(profile.includes('Organizer view'));
// Rows with live summaries.
for (const t of ['Family members', 'Family details',
  'Invite a family member', 'My shelters', 'Invite me to serve',
  'Service history', 'Notifications', 'Who can see my information',
  'Change phone number', 'Sign out'])
  assert.ok(profile.includes(`title="${t}"`), t);
assert.ok(profile.includes("navigate('NotificationSettings')"));
// Invite form behind its row, not always expanded.
assert.ok(profile.includes('inviteOpen &&') || profile.includes('canInvite && inviteOpen'));
// Setup gains program + channel settings at top.
const setup = role.slice(role.indexOf('export function SetupHubScreen'),
  role.indexOf('export function ShelterEditScreen'));
assert.ok(setup.indexOf('title="Program settings"')
  < setup.indexOf('title="Import past meals"'));
assert.ok(setup.includes("navigate('ChannelSettings')"));
// One Notifications page: push + WhatsApp toggles together.
assert.ok(notif.includes('export function NotificationSettingsScreen'));
assert.ok(notif.includes('<PushNotificationsCard />'));
assert.ok(notif.includes('api.setMyWhatsAppMessages'));
// Picture: no description, edit badge bottom-right (Kamal, Dec 28).
assert.ok(!pic.includes('Tap your picture'));
assert.ok(!pic.includes('Signed-in volunteers see'));
assert.ok(!pic.includes('Only you see'));
assert.ok(pic.includes('styles.editBadge'));
assert.ok(pic.includes('name="pencil"'));
console.log('profile IA tests passed');
