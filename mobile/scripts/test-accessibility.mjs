import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
// Contrast guard (#27): theme tokens used for text must pass WCAG AA
// 4.5:1 on their surfaces; switch track 3:1 non-text + white label 4.5.
const theme = readFileSync(new URL('../src/theme/index.ts', import.meta.url), 'utf8');
const token = (name) => {
  const m = theme.match(new RegExp(`${name}:\\s*'(#[0-9A-Fa-f]{6})'`));
  assert.ok(m, `token ${name} not found`);
  return m[1];
};
const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
const pairs = [
  ['text', 'surface', 4.5], ['muted', 'surface', 4.5],
  ['purple', 'surface', 4.5], ['goldText', 'goldTint', 4.5],
  ['goldText', 'surface', 4.5], ['warning', 'warningTint', 4.5],
  ['success', 'successTint', 4.5], ['danger', 'dangerTint', 4.5],
  ['maroon', 'maroonTint', 4.5], ['switchOff', 'surface', 3],
];
for (const [fg, bg, min] of pairs) {
  const r = ratio(token(fg), token(bg));
  assert.ok(r >= min, `${fg} on ${bg} = ${r.toFixed(2)} < ${min}`);
}
assert.ok(ratio('#FFFFFF', token('switchOff')) >= 4.5, 'white OFF label');
assert.ok(ratio('#FFFFFF', token('success')) >= 4.5, 'white ON label');
console.log('accessibility contrast tests passed');

// Organizer dense-form required sweep (#27): fields whose action or
// backend validation cannot proceed blank must use TextField's
// required prop (visible suffix + accessibility label + web
// aria-required), not only say "(required)" in label text.
import { fileURLToPath } from 'node:url';
const screensDir = fileURLToPath(new URL('../src/screens/', import.meta.url));
const organizerFiles = [
  'CoordinatorScreens.tsx', 'GuardrailScreens.tsx',
  'InviteLinkScreens.tsx', 'OrganizerToolsScreens.tsx',
  'ProgramScreens.tsx', 'RoleScreens.tsx', 'SimulationScreens.tsx',
];
const requiredLabels = [
  'Date (YYYY-MM-DD)', 'Title', 'Post text', 'Host family name',
  'New organizer mobile number', 'Mobile number to block',
  'Mobile number to invite to beta', 'Group name',
  'Welcome message group size',
  'Opt-out warning threshold (% of sent)',
  'Mobile / WhatsApp number', 'Name',
];
let organizerSource = '';
for (const file of organizerFiles) {
  const source = readFileSync(join(screensDir, file), 'utf8');
  organizerSource += source;
  for (const match of source.matchAll(/<TextField\b([\s\S]*?)(?:\/>|>)/g)) {
    const attrs = match[1];
    if (/label=(?:"[^"]*\(required|\{[^}]*\(required)/.test(attrs)) {
      assert.ok(/\brequired(?:\s|=)/.test(attrs),
        `${file}: label-only required field lacks required prop: ${attrs.trim().slice(0, 120)}`);
    }
  }
}
for (const label of requiredLabels) {
  const escaped = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  assert.ok(new RegExp(`<TextField required label="${escaped}"`).test(organizerSource),
    `organizer required field missing required prop: ${label}`);
}
assert.ok(/required=\{kind === 'family_invite'\}/.test(organizerSource),
  'simulation Member ID must be conditionally required');
const ui = readFileSync(new URL('../src/components/ui.tsx', import.meta.url), 'utf8');
assert.ok(ui.includes("'aria-required': true"), 'web aria-required missing');
assert.ok(ui.includes('`${props.accessibilityLabel}, required`'),
  'custom accessibility labels must retain required state');
console.log('accessibility organizer required-field tests passed');
