import assert from 'node:assert';
import { readFileSync } from 'node:fs';

// releaseLogic.ts is plain TS with types; strip the few type
// annotations for a dependency-free node test.
let src = readFileSync(new URL('../src/utils/releaseLogic.ts', import.meta.url), 'utf8');
src = src
  .replace(/export type[\s\S]*?;\n/g, '')
  .replace(/export interface[\s\S]*?\n}\n/g, '')
  .replace(/: string/g, '').replace(/: number/g, '')
  .replace(/: boolean/g, '').replace(/: AppConfig \| null/g, '')
  .replace(/: UpdateDecision/g, '').replace(/, fallback = true/g, ', fallback = true')
  .replace(/: Record<string, string>/g, '')
  .replace(/export /g, '');
const { compareVersions, updateDecision, flagEnabled } =
  new Function(`${src}; return { compareVersions, updateDecision, flagEnabled };`)();

assert.equal(compareVersions('0.1.0', '0.1.0'), 0);
assert.equal(compareVersions('0.2.0', '0.10.0'), -1);
assert.equal(compareVersions('1.0', '0.9.9'), 1);

const cfg = {
  release_track: 'beta', beta_invite_only: true,
  min_supported_app_version: '0.2.0', latest_app_version: '0.3.0',
  maintenance_message: '', feature_flags: { profile_picture: false },
};
assert.equal(updateDecision('0.1.0', cfg).kind, 'store_update_required');
assert.equal(updateDecision('0.2.0', cfg).kind, 'ok');
assert.equal(updateDecision('0.1.0', null).kind, 'ok');
assert.equal(updateDecision('0.3.0',
  { ...cfg, maintenance_message: 'Back soon' }).kind, 'maintenance');
assert.equal(flagEnabled(cfg, 'profile_picture'), false);
assert.equal(flagEnabled(cfg, 'unknown_flag'), true);
assert.equal(flagEnabled(null, 'profile_picture'), true);
console.log('release logic tests passed');
