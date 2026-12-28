// Unit tests: deterministic ~100 profile character variants.
// Run: npm run test:profile-character
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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
// Bubbles everywhere a picture is available (Kamal, Dec 28):
// Home needing-help, Manage volunteers, family members all pass
// avatarUrl. No picture description on Profile (Kamal, Dec 28):
// an edit badge bottom-right says tap to change it.
const read = (f) => readFileSync(new URL(f, import.meta.url), 'utf8');
assert.ok(read('../src/screens/HomeScreens.tsx')
  .includes('avatarUrl={x.host_family_avatar_url}'));
assert.ok(read('../src/screens/RoleScreens.tsx')
  .includes('avatarUrl={m.family?.avatar_url}'));
assert.ok(read('../src/screens/VolunteerScreens.tsx')
  .includes('avatarUrl={m.is_minor ? null : m.avatar_url}'));
const card = read('../src/components/ProfilePicture.tsx');
assert.ok(!card.includes('Tap your picture'));
assert.ok(!card.includes('Signed-in volunteers see'));
assert.ok(!card.includes('Only you see this'));
assert.ok(card.includes('styles.editBadge'));
assert.ok(card.includes('name="pencil"'));
console.log(`profile character: all tests passed (${seen.size}/100 variants seen)`);
