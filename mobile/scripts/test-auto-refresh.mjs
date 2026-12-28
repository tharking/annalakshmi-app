import assert from 'node:assert/strict';
import {
  LIST_POLL_MS, backgroundRefreshError, shouldBackgroundRefresh,
} from '../src/utils/autoRefresh.ts';

assert.equal(LIST_POLL_MS, 60_000);
// Polls only while focused, idle, and app active.
assert.equal(shouldBackgroundRefresh(
  { focused: true, inFlight: false, appState: 'active' }), true);
assert.equal(shouldBackgroundRefresh(
  { focused: false, inFlight: false, appState: 'active' }), false);
assert.equal(shouldBackgroundRefresh(
  { focused: true, inFlight: true, appState: 'active' }), false);
assert.equal(shouldBackgroundRefresh(
  { focused: true, inFlight: false, appState: 'background' }), false);
assert.equal(shouldBackgroundRefresh(
  { focused: true, inFlight: false, appState: 'inactive' }), false);
// Failed background refresh keeps good data; error only with no data.
assert.equal(backgroundRefreshError(true, 'boom'), undefined);
assert.equal(backgroundRefreshError(false, 'boom'), 'boom');
console.log('auto-refresh tests passed');
