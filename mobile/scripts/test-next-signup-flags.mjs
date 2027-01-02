import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Home hero (Kamal, Jan 1 2027): View Signup details always,
// labelled shelter link, Needs-attention flags, no Delivery
// button replacing details.
const home = read('src/screens/HomeScreens.tsx');
assert.match(home, /title="View Signup details"/);
assert.ok(!home.includes('title="Delivery"'));
assert.match(home, /shelter`}/);
assert.match(home, /textDecorationLine: 'underline'/);
assert.match(home, /<ActionItemsList items=\{next\.action_items\}/);
assert.ok(!home.includes('label="Looking for a substitute"'));

// Detail landing: same flag list atop the page.
const detail = read('src/screens/SignupDetailScreens.tsx');
assert.match(detail, /<SignupRows s=\{s\}/); // 7-row list carries row_status
assert.ok(!detail.includes('Signup workspace'));

// Flag component: All set, +N more, pics/complete -> Wrap up
// section on the detail (openSignup), never the sheet directly.
const flags = read('src/components/ActionItems.tsx');
assert.match(flags, /All set ✓/);
assert.match(flags, /more in details/);
assert.match(flags, /'wrapup'/);
assert.ok(!flags.includes("navigate('CompleteSignup'"));
assert.match(flags, /NEEDS ATTENTION/);

console.log('next signup flags tests passed');
