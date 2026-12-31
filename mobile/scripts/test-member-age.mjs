// Explicit Child under 18 answer guards (issue #68, PR #214 split A).
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');
const q = read('src/screens/MemberAgeQuestion.tsx');
for (const label of ['Child under 18? (required)', 'accessibilityRole="radiogroup"',
  "'Yes'", "'No'"]) assert.ok(q.includes(label), `question ${label}`);
for (const file of ['FamilyShelterDetailScreens', 'OnboardingWizardScreens',
  'OnboardingScreens', 'RoleScreens', 'VolunteerScreens']) {
  const src = read(`src/screens/${file}.tsx`);
  assert.ok(src.includes('MemberAgeQuestion'), `${file} uses age question`);
  assert.ok(!src.includes('<ToggleRow label="Child under 18"'),
    `${file} no age toggle default`);
}
for (const file of ['FamilyShelterDetailScreens', 'OnboardingWizardScreens',
  'OnboardingScreens', 'RoleScreens']) {
  assert.ok(read(`src/screens/${file}.tsx`)
    .includes('Choose Yes or No for Child under 18'),
  `${file} blocks unanswered`);
}
console.log('member-age ok');
