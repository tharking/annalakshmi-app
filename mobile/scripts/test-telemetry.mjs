import assert from 'node:assert/strict';
import {
  buildClientErrorPayload, buildEventPayload, cleanIdentifier,
  endpointPattern, sanitizeProperties, shouldSendTelemetry,
} from '../src/utils/telemetryLogic.ts';

// Allowlisted event with safe properties passes.
const ok = buildEventPayload('invite_accepted', 'Shifts',
  { role: 'cook', source: 'link' });
assert.equal(ok.event, 'invite_accepted');
assert.equal(ok.screen, 'Shifts');
assert.deepEqual(ok.properties, { role: 'cook', source: 'link' });

// Unknown events are dropped.
assert.equal(buildEventPayload('page_click', 'Home'), null);
assert.equal(buildEventPayload('', 'Home'), null);

// Non-allowlisted property keys are dropped, never sent.
assert.deepEqual(
  sanitizeProperties({ role: 'cook', phone: '4255550123', name: 'Priya' }),
  { role: 'cook' });

// Phone-shaped or email values drop the whole event.
assert.equal(buildEventPayload('screen_view', '425-555-0123'), null);
assert.equal(
  buildEventPayload('api_error', 'Home',
    { endpoint: 'priya@example.com', status: '500' }),
  null);
assert.equal(cleanIdentifier('+1 (425) 555-0123'), null);
assert.equal(cleanIdentifier('priya@example.com'), null);
assert.equal(cleanIdentifier('HealthUsage'), 'HealthUsage');

// Endpoint patterns collapse ids and tokens.
assert.equal(
  endpointPattern('shifts/3fa85f64-5717-4562-b3fc-2c963f66afa6/apply/'),
  'shifts/:id/apply/');
assert.equal(endpointPattern('offers/123/accept/'), 'offers/:id/accept/');
assert.equal(
  endpointPattern('invite-links/abcdefghijklmnopqrstuvwxyz0123456789/redeem/'),
  'invite-links/:id/redeem/');
assert.equal(endpointPattern('telemetry/events/'), 'telemetry/events/');

// Crash payload truncates and keeps type/screen.
const crash = buildClientErrorPayload(
  { name: 'TypeError', message: 'x'.repeat(3000), stack: 'y'.repeat(9000) },
  'Home', '17.4');
assert.equal(crash.error_type, 'TypeError');
assert.equal(crash.message.length, 2000);
assert.equal(crash.stack.length, 8000);
assert.equal(buildClientErrorPayload(
  { name: '4255550123', message: 'boom' }, 'Home', ''), null);

// Push registration outcomes are allowlisted with the result
// code in status (error codes stay distinct from denial).
const pushReg = buildEventPayload('push_registration', 'Notifications',
  { status: 'token_error', source: 'prompt' });
assert.equal(pushReg.event, 'push_registration');
assert.deepEqual(pushReg.properties,
  { status: 'token_error', source: 'prompt' });

// Opt-out gate.
assert.equal(shouldSendTelemetry(false), true);
assert.equal(shouldSendTelemetry(true), false);

console.log('telemetry tests passed');
