// Unit tests: deterministic ~100 profile character variants.
// Run: npm run test:profile-character
import assert from 'node:assert/strict';
import {
  PROFILE_CHARACTER_VARIANTS, profileCharacter,
  profileCharacterVariant,
} from '../src/utils/profileCharacter.ts';

assert.equal(PROFILE_CHARACTER_VARIANTS, 100);
// Deterministic: same name (any case/spacing) -> same variant.
assert.equal(profileCharacterVariant('Priya Sharma'),
  profileCharacterVariant('  priya   sharma '));
assert.deepEqual(profileCharacter('Priya Sharma'),
  profileCharacter('Priya Sharma'));
// Range + spread: many names cover most of the 100 variants.
const seen = new Set();
const first = ['Asha', 'Priya', 'Meera', 'Kavita', 'Anita', 'Ravi',
  'Arjun', 'Vikram', 'Sanjay', 'Deepak', 'Lakshmi', 'Divya',
  'Nisha', 'Rohan', 'Kiran', 'Manoj', 'Seema', 'Rajesh', 'Geeta',
  'Amit'];
const last = ['Sharma', 'Patel', 'Nair', 'Iyer', 'Khan', 'Singh',
  'Rao', 'Menon', 'Das', 'Kaur'];
for (const f of first) {
  for (const l of last) {
    const v = profileCharacterVariant(`${f} ${l}`);
    assert.ok(v >= 0 && v < 100, `variant in range: ${v}`);
    seen.add(v);
  }
}
assert.ok(seen.size >= 80, `variants spread, saw ${seen.size}`);
// Traits are always present and from the palettes.
for (const name of ['Asha Rao', 'Ravi Menon', '']) {
  const c = profileCharacter(name);
  assert.ok(c.skin && c.outfit && c.background);
  assert.ok(['bun', 'long', 'short', 'curly', 'covered']
    .includes(c.hairStyle));
  assert.ok(['diya', 'lotus', 'pot', 'leaf', 'none']
    .includes(c.accessory));
}
console.log(`profile character: all tests passed (${seen.size}/100 variants seen)`);
