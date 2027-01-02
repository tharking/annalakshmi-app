import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const c=read('src/components/HostPlanCard.tsx');
for(const x of ['Cooking & pickup','Payment: this Signup only','Mark handed over','team and organizers only']) assert.ok(c.includes(x),x);
assert.ok(read('src/screens/SignupDetailScreens.tsx').includes('<HostPlanCard'));
assert.ok(read('src/api/client.ts').includes('host-plan/'));
console.log('host plan tests passed');
// Host priority (Kamal, Jan 2 2027): only Join as Host until host set.
const main=read('src/screens/MainScreens.tsx');
for(const x of ['Join as Host for this Signup','const hostNeeded','s.contributors_open','s.delivery_help_needed']) assert.ok(main.includes(x),x);
assert.ok(!main.includes("openRoles.push('contributor');\n  if (!s.delivery_family)"),'no unconditional contributor/delivery CTA');
