// Cook-together folded into instant contributor (Dec 28 2026):
// no party/guest surface, no contributor cap, tagline kept.
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../src/', import.meta.url));
const files = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.(ts|tsx)$/.test(name)) files.push(path);
  }
};
walk(root);
const all = files.map((f) => readFileSync(f, 'utf8')).join('\n');
for (const gone of [
  'PartyDetail', 'GuestAskForm', 'PartyOnlyCard',
  'requestToJoinParty', 'capacity_guests', 'guest spot',
  'seats are full', 'cookTogether, setCookTogether',
  'api.parties', 'accepted_guest_count', 'spots_left',
]) assert.ok(!all.includes(gone), `must be gone: ${gone}`);
for (const kept of [
  'Cook together. Serve with love.',
  'Join as contributor',
  'contributor_family_ids',
  'Venmo:', 'PayPal:', 'Claim supplies',
]) assert.ok(all.includes(kept), `must remain: ${kept}`);
const main = readFileSync(join(root, 'screens/MainScreens.tsx'), 'utf8');
assert.ok(main.includes('isContributor'), 'contributor state on card');
assert.ok(main.includes("title=\"Menu & supplies\"")
  || main.includes('Menu & supplies'), 'menu destination');
console.log('cook together fold ok');
