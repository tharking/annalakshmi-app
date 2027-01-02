import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
const w=read('src/components/SignupWorkspace.tsx');
for(const x of ['Signup workspace','Team','Menu','Supplies','Delivery','Pics','Plan','Wrap up','ActionItemsList']) assert.ok(w.includes(x),x);
const d=read('src/screens/SignupDetailScreens.tsx');
assert.ok(d.includes('<SignupWorkspace'));
assert.ok(!d.includes('title="People & roles"'));
console.log('signup workspace tests passed');
