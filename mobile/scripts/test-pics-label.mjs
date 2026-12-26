import assert from 'node:assert/strict';
import {
  picsSharedLine, waitingStageLabel, WAITING_STAGE_GENERIC,
} from '../src/utils/picsLabel.ts';

assert.equal(waitingStageLabel(0), 'Pics needed');
assert.equal(waitingStageLabel(undefined), 'Pics needed');
assert.equal(waitingStageLabel(null), 'Pics needed');
assert.equal(waitingStageLabel(1), 'Details needed');
assert.equal(waitingStageLabel(3), 'Details needed');
assert.equal(WAITING_STAGE_GENERIC, 'Needs pics / details');
assert.equal(picsSharedLine(0), null);
assert.equal(picsSharedLine(1), '✓ 1 pic shared');
assert.equal(picsSharedLine(3), '✓ 3 pics shared');
console.log('pics label tests passed');
