// Unit tests for the pure permission decisions.
// Run: npm run test:permissions   (Node 22.6+ strips TS types)
import assert from 'node:assert/strict';
import {
  nextPermissionStep, pushDefaultAction,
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

// Push ON by default: preference defaults true, one prompt after
// sign-in/onboarding, opt-out and OS denial respected.
assert.equal(pushDefaultAction(
  { pushEnabled: true, step: 'request', alreadyPrompted: false }),
  'prompt');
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

console.log('permission logic: all tests passed');
