import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const c=read('src/components/TeamInviteCard.tsx');
for(const x of ['Invite to your team','Invite as contributor','Invite for delivery','pending count only','never who declined','Change cap or close joins in Host plan']) assert.ok(c.includes(x),x);
assert.ok(read('src/screens/SignupDetailScreens.tsx').includes('<TeamInviteCard'));
assert.ok(read('src/api/client.ts').includes('team-invites/'));
console.log('team invite tests passed');
