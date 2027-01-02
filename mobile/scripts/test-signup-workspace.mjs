import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
const read=(p)=>readFileSync(new URL(`../${p}`,import.meta.url),'utf8');
// Simplify 2 (Kamal, Jan 1 2027): one 7-row icon list, no
// workspace/host-plan/wrap-up cards on the detail landing.
assert.ok(!existsSync(new URL('../src/components/SignupWorkspace.tsx',import.meta.url)));
const rows=read('src/components/SignupRows.tsx');
for(const x of ['People & roles','Shelters','Menu & supplies','Cooking','Delivery','Pics','Wrap up','row_status']) assert.ok(rows.includes(x),x);
const d=read('src/screens/SignupDetailScreens.tsx');
assert.ok(d.includes('<SignupRows'));
assert.ok(d.includes('Message your team'));
assert.ok(d.includes('Feed — this Signup only'));
assert.ok(!d.includes('Signup workspace'));
const main=read('src/screens/MainScreens.tsx');
const menu=main.slice(main.indexOf('export function MenuSuppliesScreen'));
assert.ok(menu.includes('What is on the menu?'));
assert.ok(menu.includes('menu_text'));
assert.ok(!menu.includes('Search menu'));
assert.ok(!menu.includes('Add a new menu item'));
assert.ok(!menu.includes('RecipeDetails'));
console.log('simplify signup rows tests passed');
