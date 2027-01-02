import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const c=read('src/components/WrapUpCard.tsx');
for(const x of ['Wrap up','Thank-you preview','Flag this pic','Request an organizer change','Remove a contributor','Send request to organizers','Approve','Decline']) assert.ok(c.includes(x),x);
assert.ok(read('src/screens/CompleteSignupScreen.tsx').includes('<WrapUpCard'));
assert.ok(read('src/api/client.ts').includes('thank-you-preview/'));
assert.ok(read('src/api/client.ts').includes('change-requests/'));
console.log('wrap up tests passed');
