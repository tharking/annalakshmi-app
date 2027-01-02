import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
// Simplify 4: no change requests; organizer edits directly.
const c=read('src/components/WrapUpCard.tsx');
for(const x of ['Thank-you preview','Flag this pic']) assert.ok(c.includes(x),x);
assert.ok(!c.includes('Request an organizer change'));
assert.ok(read('src/screens/CompleteSignupScreen.tsx').includes('<WrapUpCard'));
const client=read('src/api/client.ts');
assert.ok(client.includes('thank-you-preview/'));
assert.ok(!client.includes('change-requests/'));
for(const x of ['organizer-edit/','add-shelter/','cancel/','remove-team-member/']) assert.ok(client.includes(x),x);
const detail=read('src/screens/SignupDetailScreens.tsx');
for(const x of ['Open roles','Remove people','Organizer edits','Add a shelter','Cancel Signup']) assert.ok(detail.includes(x),x);
console.log('wrap up tests passed');
