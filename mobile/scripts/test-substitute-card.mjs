import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// One SubstituteCard, every surface (Kamal, Jan 1 2027).
const card = read('src/components/SubstituteCard.tsx');
for (const label of [
  "Can't make it?", 'Find a substitute', 'Ask all volunteers',
  'Looking for a substitute', 'Ask more families',
  'Cancel search — we can serve after all', 'Keep looking',
  'Assign someone else', 'Substitute offered',
]) assert.ok(card.includes(label), label);
assert.match(card, /api\.cancelReplacement/);
assert.match(card, /api\.confirmReplacement/);
assert.match(card, /api\.declineReplacementClaim/);

for (const [file, marker] of [
  ['src/screens/HomeScreens.tsx', '<SubstituteCard shiftId={next.shift_id}'],
  ['src/screens/SignupDetailScreens.tsx', '<SubstituteCard'],
  ['src/screens/MainScreens.tsx', '<SubstituteCard shiftId={s.id}'],
]) assert.ok(read(file).includes(marker), file);

// People picker remains the ask-more path and reloads state.
const detail = read('src/screens/SignupDetailScreens.tsx');
assert.match(detail, /Ask more families/);
assert.match(detail, /api\.requestReplacement\(myOffer\.id/);

console.log('substitute card tests passed');
