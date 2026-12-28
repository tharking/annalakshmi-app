import assert from 'node:assert/strict';
import {
  capMenuNames, cardMenuLine, confirmDialogDetailLines, partyMenuLine,
} from '../src/utils/menuDisplay.ts';

assert.equal(capMenuNames(['Rajma', 'Rice']), 'Rajma, Rice');
assert.equal(capMenuNames(['A', 'B', 'C', 'D', 'E']), 'A, B, C, D +1 more');
// Chosen menu shows on any future stage, incl. driver/cook needed.
for (const stage of ['unassigned', 'confirmed']) {
  assert.equal(cardMenuLine({ menuNames: ['Rajma'], isPast: false, stage,
    hasCook: true, hasDelivery: false }), 'Menu: Rajma');
}
assert.equal(cardMenuLine({ menuNames: [], isPast: false,
  stage: 'unassigned', hasCook: true, hasDelivery: false }),
  'Menu: host to choose'); // driver needed
assert.equal(cardMenuLine({ menuNames: [], isPast: false,
  stage: 'unassigned', hasCook: false, hasDelivery: false }), null);
assert.equal(cardMenuLine({ menuNames: ['Rajma'], isPast: true,
  stage: 'confirmed', hasCook: true, hasDelivery: true }), null);
assert.deepEqual(confirmDialogDetailLines(['Rajma', 'Rice'], [
  { name: 'Harbor Shelter', address: '1 Harbor Way', notes: 'Side door' },
  { name: 'Garden Shelter', city: 'Bellevue', area: 'Eastside' },
]), ['Menu: Rajma, Rice', 'Harbor Shelter address: 1 Harbor Way',
  'Harbor Shelter notes: Side door',
  'Garden Shelter address: Eastside, Bellevue']);
assert.deepEqual(confirmDialogDetailLines([], [{ name: 'X' }]), []);
assert.equal(partyMenuLine([{ name: 'Rajma' }]), 'Menu: Rajma');
assert.equal(partyMenuLine([]), 'Menu not chosen yet');
console.log('menu display tests passed');
