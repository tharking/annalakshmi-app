// Privacy / Terms links (#21, Kamal Dec 31 2026): quiet sign-in
// footer only, no sign-in copy added; same links as Profile rows.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

const legal = read('src/components/LegalLinks.tsx');
for (const s of [
  "legalUrl(page: 'privacy' | 'terms')",
  "replace(/\\/api\\/v1\\/?$/, '')",
  'LegalFooterLinks',
  'LegalProfileRows',
  "'Privacy'",
  "'Terms'",
  "'Privacy policy'",
  "'Terms of use'",
  'minHeight: 44',
  'maxFontSizeMultiplier={2}',
  'Could not open the Privacy page',
  'Could not open the Terms page',
]) assert.ok(legal.includes(s), `legal links ${s}`);

const auth = read('src/screens/AuthScreens.tsx');
assert.ok(auth.includes('<LegalFooterLinks'), 'sign-in footer');
assert.ok(
  auth.indexOf('Sewa Seattle') < auth.indexOf('<LegalFooterLinks'),
  'footer under by Sewa Seattle');
// Sign-in flow stays uncomplicated: no added account-action or
// non-WhatsApp help copy (Kamal, Dec 31).
for (const s of ['Sign in or create', 'No WhatsApp?', 'How we use your number']) {
  assert.ok(!auth.includes(s), `no clutter copy: ${s}`);
}

const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('<LegalProfileRows />'), 'profile rows');
assert.ok(
  main.indexOf('My privacy choices') < main.indexOf('<LegalProfileRows />'),
  'profile rows under My privacy choices');
console.log('legal-links ok');
