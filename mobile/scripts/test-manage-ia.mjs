import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const role = readFileSync(new URL('../src/screens/RoleScreens.tsx', import.meta.url), 'utf8');
const main = readFileSync(new URL('../src/screens/MainScreens.tsx', import.meta.url), 'utf8');
const manage = role.slice(role.indexOf('export function ManageHubScreen'), role.indexOf('export function SetupHubScreen'));
const setup = role.slice(role.indexOf('export function SetupHubScreen'), role.indexOf('export function ShelterEditScreen'));
// Manage = queues only: no tiles, no Signups row, no Generate button.
assert.ok(!manage.includes('StatTiles'));
assert.ok(!manage.includes('title="Signups"'));
assert.ok(!manage.includes('GenerateSignupsButton'));
for (const t of ['Volunteers','Thank-you posts','Shelters','Health & usage','Setup'])
  assert.ok(manage.includes(`title="${t}"`), t);
// Badges: volunteers exclude inactive; thank-you counts ready only.
assert.ok(!manage.includes('att?.inactive'));
assert.ok(manage.includes('badgeCount={att?.ready_for_post ?? 0}'));
// Setup slimmed of duplicates; occasional jobs stay.
for (const t of ['Upload volunteers','Volunteers needing attention','Program settings','Add shelter','WhatsApp / Facebook / Instagram'])
  assert.ok(!setup.includes(`title="${t}"`), t);
for (const t of ['Import past meals','Family cleanup','Welcome messages','Same phone number twice','Matched records'])
  assert.ok(setup.includes(`title="${t}"`), t);
// Signups + does Add/Generate in place, never bounces to Manage.
assert.ok(main.includes("setPlusMode('add')"));
assert.ok(main.includes("setPlusMode('generate')"));
assert.ok(main.includes('<GenerateSignupsButton onDone='));
assert.ok(main.includes('api.createShift'));
assert.ok(!main.includes('Create one Signup in Manage'));
assert.ok(!main.includes("'Next 12 weeks, in Manage'"));
// Profile duplicates removed; Channel settings keeps its one home.
assert.ok(!main.includes('Manage shelters, Signups and volunteers'));
assert.ok(!main.includes('Add a shelter (setup)'));
assert.equal(main.split('title="Program settings"').length - 1, 1);
assert.ok(main.includes('WhatsApp / Facebook / Instagram settings'));
console.log('manage IA tests passed');
