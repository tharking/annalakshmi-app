// #158/#160: FamilyProfile header back must be an explicit tap
// target returning Profile section shortcuts to the Profile tab.
// #159: privacy Save returns to Profile only after a successful
// write; a failed write stays on the form with an error.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const nav = readFileSync(
  new URL('../src/navigation/index.tsx', import.meta.url), 'utf8');
const vol = readFileSync(
  new URL('../src/screens/VolunteerScreens.tsx', import.meta.url), 'utf8');

for (const expected of [
  'headerLeft: () => (',
  'accessibilityLabel="Back"',
  'hitSlop={12}',
  "if (route.params?.section) {",
  "navigation.navigate('Tabs', { screen: 'Profile' });",
  'navigation.canGoBack()',
  'navigation.goBack();',
]) {
  assert.ok(nav.includes(expected), `missing back fix: ${expected}`);
}

const save = vol.slice(vol.indexOf('await api.updateMemberConsents'));
assert.ok(save.indexOf('setDiagnosticsOptedOut')
  < save.indexOf("navigation.navigate('Tabs', { screen: 'Profile' })"),
  'return to Profile must happen after the write succeeds');
assert.ok(save.includes("setError(errText(e, 'That did not go through.'));"),
  'failed save must show an error and stay');
assert.ok(save.indexOf('catch (e)')
  < save.indexOf("if (only === 'privacy')"),
  'navigation must not run on the failure path');
console.log('profile-back tests passed');
