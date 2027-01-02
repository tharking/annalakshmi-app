import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const c=read('src/components/MessageTeamCard.tsx');
for(const x of ['Message team','Preset updates to your team','Send to team','Activity','left today']) assert.ok(c.includes(x),x);
assert.ok(read('src/screens/SignupDetailScreens.tsx').includes('<MessageTeamCard'));
assert.ok(read('src/api/client.ts').includes('message-team/'));
assert.ok(read('src/api/client.ts').includes('activity/'));
console.log('message team tests passed');
