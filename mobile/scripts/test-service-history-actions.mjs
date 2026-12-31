// Service history row actions (Kamal, Dec 31 2026): every row
// gets View Signup details, at most one server-decided primary,
// auto chips from server labels only.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { historyChips } from '../src/utils/historyGroups.ts';

const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

assert.deepEqual(historyChips({
  lifecycleStage: 'waiting_for_pics', lifecycleLabel: 'Pics needed',
  nextAction: 'complete_signup',
}), ['Pics needed']);
assert.deepEqual(historyChips({
  lifecycleStage: 'ready_for_post', nextAction: 'review_thank_you',
  completionLabel: '◷ Auto-completed by app · Jan 4',
  thankYouNoPics: true,
}), ['Ready for post', '◷ Auto-completed by app · Jan 4',
  'No pics — text thank-you']);
assert.deepEqual(historyChips({
  lifecycleStage: 'ready_for_post', nextAction: null,
  completionLabel: 'Completed by host',
}), ['Ready for post — organizer will post the thank-you',
  'Completed by host']);
// Public history: server withholds attribution, plain chip only.
assert.deepEqual(historyChips({
  lifecycleStage: 'ready_for_post', nextAction: null,
  completionLabel: null,
}), ['Ready for post — organizer will post the thank-you']);
assert.deepEqual(historyChips({
  lifecycleStage: 'cancelled',
  cancellationLabel: '⊘ Auto-cancelled by app · Jan 4 · No family signed up',
}), ['⊘ Auto-cancelled by app · Jan 4 · No family signed up']);
assert.deepEqual(historyChips({
  lifecycleStage: 'completed', completionLabel: 'Completed by host',
}), ['Completed by host']);
assert.deepEqual(historyChips({
  lifecycleLabel: 'Declined',
}), ['Declined']);

const card = read('src/components/HistorySignupCard.tsx');
for (const label of ['View Signup details ›', 'Complete Signup',
  'Review thank-you post', "'CompleteSignup'", "section: 'post'"]) {
  assert.ok(card.includes(label), `card ${label}`);
}
for (const screen of ['src/screens/FamilyShelterDetailScreens.tsx',
  'src/screens/VolunteerScreens.tsx',
  'src/screens/RoleScreens.tsx']) {
  assert.ok(read(screen).includes('HistorySignupCard'),
    `${screen} uses shared history card`);
}
const groups = read('src/utils/historyGroups.ts');
for (const field of ['nextAction', 'completionLabel',
  'cancellationLabel', 'thankYouNoPics']) {
  assert.ok(groups.includes(field), `historyGroups ${field}`);
}
console.log('service-history-actions ok');
