import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
const screen = read('src/screens/ManualSignupScreen.tsx');
for (const text of [
  'Record a Signup manually', '1 · Pick the day', '2 · Shelters',
  '3 · Team', '4 · Pics', 'Preview & save', 'Ready for post',
  'Pics needed', 'Needs a family', 'Same as host',
  'Consent confirmed for all pics', 'Notify the team',
  'recordManualSignup',
]) assert.ok(screen.includes(text), text);
const main = read('src/screens/MainScreens.tsx');
assert.match(main, /Record a Signup manually/);
assert.match(main, /navigate\('ManualSignup'\)/);
const client = read('src/api/client.ts');
assert.match(client, /signups\/manual\//);
console.log('manual signup mobile guards ok');
