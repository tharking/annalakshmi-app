// Regression guard: a component must not return early (return null /
// return <JSX>) before calling hooks further down. When the early
// return stops being taken, React sees more hooks than the previous
// render and crashes. ConfirmHost did exactly this: every confirm
// dialog (e.g. Sign out on Profile) crashed on open.
//
// Heuristic scan of src/**/*.tsx: a top-level (2-space indent)
// `if (...) return ...;` inside a component, followed later in the
// same function by a hook call at 2-space indent. Returns inside
// callbacks/effects are indented deeper and are not flagged.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const srcDir = fileURLToPath(new URL('../src/', import.meta.url));
const hookRe = /^ {2}(const [^=]+ = )?(React\.)?use[A-Z]\w*\(/;
const earlyReturnRe = /^ {2}if \(.+\) return\b/;
const functionRe = /^(export )?(default )?function \w+/;

const violations = [];
function scan(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) { scan(path); continue; }
    if (!entry.name.endsWith('.tsx')) continue;
    const lines = readFileSync(path, 'utf8').split('\n');
    let earlyReturnAt = -1;
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      if (functionRe.test(line) || line === '}') earlyReturnAt = -1;
      if (earlyReturnRe.test(line)) earlyReturnAt = i;
      if (earlyReturnAt >= 0 && i > earlyReturnAt && hookRe.test(line)) {
        violations.push(
          `${path.replace(srcDir, 'src/')}:${earlyReturnAt + 1} early return `
          + `before hook at line ${i + 1}: ${line.trim()}`);
        earlyReturnAt = -1;
      }
    }
  }
}
scan(srcDir);
assert.deepEqual(violations, [],
  `hooks after early return:\n${violations.join('\n')}`);
console.log('hooks-order tests passed');
