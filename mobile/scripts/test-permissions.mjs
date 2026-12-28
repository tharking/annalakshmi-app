// Unit tests for the pure permission decisions.
// Run: npm run test:permissions   (Node 22.6+ strips TS types)
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  nextPermissionStep, pushDefaultAction, PUSH_EDUCATION,
  PERMISSION_DENIED, PERMISSION_RATIONALE,
} from '../src/utils/permissionLogic.ts';

const granted = { status: 'granted', canAskAgain: true, granted: true };
const undetermined = { status: 'undetermined', canAskAgain: true };
const deniedAskable = { status: 'denied', canAskAgain: true };
const deniedFinal = { status: 'denied', canAskAgain: false };

for (const kind of ['notifications', 'camera', 'photos']) {
  assert.equal(nextPermissionStep(granted, 'ios', kind), 'granted');
  assert.equal(nextPermissionStep(granted, 'android', kind), 'granted');
  assert.equal(nextPermissionStep(undetermined, 'ios', kind), 'request');
  assert.equal(nextPermissionStep(deniedAskable, 'android', kind), 'request');
  // OS will not ask again: Settings is the only honest next step.
  assert.equal(nextPermissionStep(deniedFinal, 'ios', kind), 'settings');
  assert.equal(nextPermissionStep(deniedFinal, 'android', kind), 'settings');
  assert.ok(PERMISSION_RATIONALE[kind].length > 40, `${kind} rationale`);
  assert.ok(PERMISSION_DENIED[kind].length > 40, `${kind} denied copy`);
}

// Web fallbacks: browser picker needs no permission; push/camera
// are not offered on web (inbox + pick pictures cover them).
assert.equal(nextPermissionStep(undefined, 'web', 'photos'), 'granted');
assert.equal(nextPermissionStep(undefined, 'web', 'notifications'), 'unsupported');
assert.equal(nextPermissionStep(undefined, 'web', 'camera'), 'unsupported');
assert.equal(nextPermissionStep(deniedFinal, 'web', 'photos'), 'granted');

// Unknown native state still goes through the OS prompt once.
assert.equal(nextPermissionStep(undefined, 'ios', 'camera'), 'request');

// Push ON by default: preference defaults true, education after
// onboarding before the OS prompt, opt-out and denial respected.
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'request', alreadyPrompted: false }),
  'educate');
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'request', alreadyPrompted: true }),
  'already_asked');
assert.equal(pushDefaultAction(
  { pushEnabled: false, step: 'request', alreadyPrompted: false }),
  'opted_out');
assert.equal(pushDefaultAction(
  { pushEnabled: false, step: 'granted', alreadyPrompted: false }),
  'opted_out');
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'granted', alreadyPrompted: true }),
  'register');
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'settings', alreadyPrompted: false }),
  'settings');
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'unsupported', alreadyPrompted: false }),
  'unsupported');


// Education copy and wiring: Signup changes + serving-meal
// invites, Allow/Not now, and no OS prompt from preparation.
assert.match(PUSH_EDUCATION.body, /changes to your Signup/);
assert.match(PUSH_EDUCATION.body, /invites to help with serving meals/);
assert.equal(PUSH_EDUCATION.allow, 'Allow');
assert.equal(PUSH_EDUCATION.notNow, 'Not now');
const pushSource = readFileSync(
  new URL('../src/utils/push.ts', import.meta.url), 'utf8');
const prepareBody = pushSource.slice(
  pushSource.indexOf('export async function preparePushOnByDefault'),
  pushSource.indexOf('export async function completePushEducation'));
assert.ok(!prepareBody.includes('prompt: true'),
  'preparation must not show the OS prompt');
assert.ok(prepareBody.includes("return 'education'"));
const completeBody = pushSource.slice(
  pushSource.indexOf('export async function completePushEducation'),
  pushSource.indexOf('/** Foreground presentation'));
assert.ok(completeBody.includes('if (!allow)'));
assert.ok(completeBody.includes('education_declined'));
assert.ok(completeBody.includes('prompt: true'),
  'Allow is the path to the OS prompt');
const navigationSource = readFileSync(
  new URL('../src/navigation/index.tsx', import.meta.url), 'utf8');
assert.ok(navigationSource.includes('pastOnboarding'));
assert.ok(navigationSource.includes('<PushEducationModal'));
assert.ok(!navigationSource.includes('ensurePushOnByDefault'));
const notificationSource = readFileSync(
  new URL('../src/screens/NotificationScreens.tsx', import.meta.url),
  'utf8');
assert.ok(notificationSource.includes('export function PushEducationModal'));
assert.ok(notificationSource.includes('PUSH_EDUCATION.allow'));
assert.ok(notificationSource.includes('PUSH_EDUCATION.notNow'));

console.log('permission logic: all tests passed');
