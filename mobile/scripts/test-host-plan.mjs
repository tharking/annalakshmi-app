import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const c=read('src/components/HostPlanCard.tsx');
for(const x of ['Cooking & pickup','Delivery help needed','Contributor joins open','Contributor cap','Payment: this Signup only','Mark handed over','team and organizers only']) assert.ok(c.includes(x),x);
assert.ok(read('src/screens/SignupDetailScreens.tsx').includes('<HostPlanCard'));
assert.ok(read('src/api/client.ts').includes('host-plan/'));
console.log('host plan tests passed');
