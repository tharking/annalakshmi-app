import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  FORCE_UPDATE_DEFAULTS, formatForceUpdateDate, hardBlockStartsAt,
  localDateKey, normalizeForceUpdateConfig,
  parseCachedForceUpdateConfig, resolveForceUpdateDecision,
  shouldCheckForUpdates, shouldReloadForOta, shouldShowSoftPrompt,
} from '../src/utils/forceUpdateLogic.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

const cfg = {
  force_update_enabled: true,
  min_android_version_code: 5,
  min_ios_build_number: 9,
  latest_android_version_code: 6,
  latest_ios_build_number: 10,
  force_update_after: '2027-01-04',
  android_update_url: 'https://play.google.com/store/apps/details?id=org.sewaseattle.annalakshmi',
  ios_update_url: 'https://apps.apple.com/app/id000000000',
};
const withinGrace = new Date(2026, 11, 28, 12, 0, 0);
const lastGraceDay = new Date(2027, 0, 4, 23, 59, 0);
const afterGrace = new Date(2027, 0, 5, 0, 0, 0);
const decide = (over) => resolveForceUpdateDecision({
  platform: 'android', build: 4, fetchedConfig: cfg,
  cachedConfig: null, now: withinGrace, ...over,
});

// Defaults are the shipped minimums / grace date.
assert.equal(FORCE_UPDATE_DEFAULTS.min_android_version_code, 5);
assert.equal(FORCE_UPDATE_DEFAULTS.min_ios_build_number, 9);
assert.equal(FORCE_UPDATE_DEFAULTS.force_update_after, '2027-01-04');

// Below min within grace: soft, with the config update link.
let d = decide({});
assert.equal(d.kind, 'soft');
assert.equal(d.belowMin, true);
assert.equal(d.minBuild, 5);
assert.equal(d.updateUrl, cfg.android_update_url);
// Grace runs through Jan 4 local; hard block starts Jan 5.
assert.equal(decide({ now: lastGraceDay }).kind, 'soft');
d = decide({ now: afterGrace });
assert.equal(d.kind, 'hard');
assert.equal(hardBlockStartsAt('2027-01-04'),
  new Date(2027, 0, 5).getTime());
// iOS uses its own minimum/link.
d = decide({ platform: 'ios', build: 8, now: afterGrace });
assert.equal(d.kind, 'hard');
assert.equal(d.minBuild, 9);
assert.equal(d.updateUrl, cfg.ios_update_url);
// At/above min but below latest: soft even after grace.
d = decide({ build: 5, now: afterGrace });
assert.equal(d.kind, 'soft');
assert.equal(d.belowMin, false);
// At latest: no prompt. Above latest: no prompt.
assert.equal(decide({ build: 6 }).kind, 'ok');
assert.equal(decide({ build: 7, now: afterGrace }).kind, 'ok');
// Web never gates; unknown build fails open.
assert.equal(decide({ platform: 'web', build: 1, now: afterGrace }).kind, 'ok');
assert.equal(decide({ build: null, now: afterGrace }).kind, 'ok');
// Kill switch wins over everything.
assert.equal(decide({
  fetchedConfig: { ...cfg, force_update_enabled: false },
  now: afterGrace,
}).kind, 'ok');
// Missing fields fall back to defaults (old backend): build 4
// softs in grace and hard-blocks after, build 5 is current.
const bare = { release_track: 'alpha' };
assert.equal(decide({ fetchedConfig: bare }).kind, 'soft');
assert.equal(decide({ fetchedConfig: bare, now: afterGrace }).kind, 'hard');
assert.equal(decide({ fetchedConfig: bare, build: 5 }).kind, 'ok');
assert.equal(decide({
  platform: 'ios', build: 9, fetchedConfig: bare,
}).kind, 'ok');
// Latest missing but min raised: latest follows min for soft.
const raised = normalizeForceUpdateConfig(
  { min_android_version_code: 7 }, 'android');
assert.equal(raised.minBuild, 7);
assert.equal(raised.latestBuild, 7);
// Explicit min 0 disables that platform's block, not a default.
assert.equal(decide({
  fetchedConfig: { ...cfg, min_android_version_code: 0,
    latest_android_version_code: 0 },
  build: 1, now: afterGrace,
}).kind, 'ok');
// Numeric strings parse; junk links are dropped, shared link works.
const parsed = normalizeForceUpdateConfig({
  min_ios_build_number: '9', latest_ios_build_number: '11',
  ios_update_url: 'javascript:alert(1)',
  update_url: 'https://example.test/update',
}, 'ios');
assert.equal(parsed.minBuild, 9);
assert.equal(parsed.latestBuild, 11);
assert.equal(parsed.updateUrl, 'https://example.test/update');
// Full timestamp: hard only after that instant.
const stamp = { ...cfg, force_update_after: '2027-01-04T00:00:00Z' };
assert.equal(decide({
  fetchedConfig: stamp, now: new Date('2027-01-03T23:59:59Z'),
}).kind, 'soft');
assert.equal(decide({
  fetchedConfig: stamp, now: new Date('2027-01-04T00:00:01Z'),
}).kind, 'hard');

// Offline: no fetch + no cache fails open.
assert.equal(decide({ fetchedConfig: null, now: afterGrace }).kind, 'ok');
// Offline with cached block: stays blocked, and grace expiring
// while offline still hard-blocks from the cached config.
assert.equal(decide({
  fetchedConfig: null, cachedConfig: cfg, now: afterGrace,
}).kind, 'hard');
assert.equal(decide({
  fetchedConfig: null, cachedConfig: cfg,
}).kind, 'soft');
// A fresh fetch beats the cache (kill switch lifts the block).
assert.equal(decide({
  fetchedConfig: { ...cfg, force_update_enabled: false },
  cachedConfig: cfg, now: afterGrace,
}).kind, 'ok');
// Cache round-trip + corrupt cache is ignored.
const cachedText = JSON.stringify({ fetched_at: 'x', config: cfg });
assert.deepEqual(parseCachedForceUpdateConfig(cachedText), cfg);
assert.equal(parseCachedForceUpdateConfig('{nope'), null);
assert.equal(parseCachedForceUpdateConfig(null), null);

// Soft prompt at most once per local day.
const today = new Date(2026, 11, 28, 9, 0, 0);
assert.equal(shouldShowSoftPrompt(null, today), true);
assert.equal(shouldShowSoftPrompt(localDateKey(today), today), false);
assert.equal(shouldShowSoftPrompt('2026-12-27', today), true);

// OTA reload once per update id, never without an id.
assert.equal(shouldReloadForOta('update-1', null), true);
assert.equal(shouldReloadForOta('update-1', 'update-1'), false);
assert.equal(shouldReloadForOta('update-2', 'update-1'), true);
assert.equal(shouldReloadForOta(null, null), false);
assert.equal(shouldReloadForOta(undefined, 'update-1'), false);

// Date copy does not shift a date-only value a day earlier.
assert.match(formatForceUpdateDate('2027-01-04'), /January 4, 2027/);

// Wiring: gate wraps auth/navigation, web/dev pass through,
// resume re-checks config without an OTA reload, hard screen
// offers Update now + Check again, native build comes from
// Constants.platform, Profile shows version + build.
const app = read('App.tsx');
assert.ok(app.indexOf('<ForceUpdateGate>')
  < app.indexOf('<AuthProvider>'));
const gate = read('src/components/ForceUpdateGate.tsx');
assert.match(gate, /Platform\.OS !== 'web' && !__DEV__/);
assert.match(gate, /checkDownloadAndReloadOtaOnce\(\)/);
assert.match(gate, /AppState\.addEventListener/);
assert.match(gate, /title="Update now"/);
assert.match(gate, /title="Check again"/);
assert.match(gate, /title="Later"/);
const resume = gate.slice(gate.indexOf('Resume: re-check'));
assert.ok(!resume.slice(0, resume.indexOf('openUpdateLink'))
  .includes('checkDownloadAndReloadOtaOnce'));
const release = read('src/utils/release.ts');
assert.match(release, /Constants\.platform\?\.android\?\.versionCode/);
assert.match(release, /Constants\.platform\?\.ios\?\.buildNumber/);
assert.match(release, /shouldReloadForOta\(check\.manifest\.id/);
assert.match(release, /setItemAsync\(OTA_RELOAD_KEY, updateId\)/);
const main = read('src/screens/MainScreens.tsx');
assert.match(main, /\(build \$\{NATIVE_BUILD\}\)/);

// Monthly automatic check: never checked / 30+ days = due;
// within 30 days = skip; below-min near deadline = daily.
const due = (over) => shouldCheckForUpdates({
  lastCheckAt: null, platform: 'android', build: 6,
  cachedConfig: cfg, now: withinGrace, ...over,
});
const iso = (d) => d.toISOString();
assert.equal(due({}), true);
assert.equal(due({ lastCheckAt: 'junk' }), true);
assert.equal(due({
  lastCheckAt: iso(new Date(withinGrace - 29 * 864e5)) }), false);
assert.equal(due({
  lastCheckAt: iso(new Date(withinGrace - 30 * 864e5)) }), true);
// Below minimum, deadline Jan 5 within 30 days of Dec 28:
// re-check daily, not monthly.
assert.equal(due({ build: 4,
  lastCheckAt: iso(new Date(withinGrace - 2 * 864e5)) }), true);
assert.equal(due({ build: 4,
  lastCheckAt: iso(new Date(withinGrace - 3600e3)) }), false);
// Below minimum but deadline far away: monthly still applies.
const farCfg = { ...cfg, force_update_after: '2027-06-01' };
assert.equal(due({ build: 4, cachedConfig: farCfg,
  lastCheckAt: iso(new Date(withinGrace - 2 * 864e5)) }), false);
assert.match(gate, /shouldCheckForUpdates/);
assert.match(gate, /applyCachedDecision/);
assert.match(read('app.config.ts'), /checkAutomatically: 'NEVER'/);
assert.match(release, /LAST_UPDATE_CHECK_KEY/);

console.log('force update tests passed');
