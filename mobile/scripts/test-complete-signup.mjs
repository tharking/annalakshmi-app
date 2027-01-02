// Complete Signup sheet guards (Kamal, Dec 30 2026).
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');
const sheet = read('src/screens/CompleteSignupScreen.tsx');
for (const label of ['1 · Food delivery completed',
  '2 · Pics reviewed', '3 · Volunteers reviewed',
  'Complete Signup', 'Tap to confirm consent', 'Delete pic',
  'Undo delete', 'Add pics', 'Take photo',
  'Auto-completed by the app because 8 days passed',
  'No pics — text thank-you', 'Money is never completed']) {
  assert.ok(sheet.includes(label), `sheet ${label}`);
}
const detail = read('src/screens/SignupDetailScreens.tsx');
assert.ok(detail.includes('cancellation_label'), 'detail auto labels');
assert.ok(detail.includes("'CompleteSignup'"), 'detail opens sheet');
const coord = read('src/screens/CoordinatorScreens.tsx');
assert.ok(coord.includes('Undo auto-completion'), 'undo in queue');
assert.ok(coord.includes('No pics — text thank-you'), 'queue no pics');
const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('Host arranging outside the app'), 'blank menu = outside app');
assert.ok(!main.includes('Confirm, ready for post'), 'old confirm gone');
console.log('complete-signup ok');
