import React from 'react';
import {
  ActivityIndicator, AppState, Linking, Modal, Platform,
  ScrollView, StyleSheet, Text, View,
} from 'react-native';
import { Button, LogoHeader, Notice } from './ui';
import { storage } from '../utils/storage';
import {
  APP_VERSION, NATIVE_BUILD, checkDownloadAndReloadOtaOnce,
  fetchAppConfig,
} from '../utils/release';
import {
  LAST_UPDATE_CHECK_KEY, formatForceUpdateDate, localDateKey,
  parseCachedForceUpdateConfig, resolveForceUpdateDecision,
  shouldCheckForUpdates, shouldShowSoftPrompt,
  type ForceUpdateDecision,
} from '../utils/forceUpdateLogic';
import { colors, radius, shadow, spacing, typography } from '../theme';

/**
 * Native force-update gate, before sign-in/Home.
 *
 * Automatic checks run at most once a month (Kamal, Jan 1
 * 2027): within 30 days of the last check, launch/resume skip
 * the OTA + config fetch and open instantly; the cached config
 * decision still applies (a cached hard block stays blocked).
 * Below-minimum builds near the hard-block deadline re-check
 * daily; Profile manual check and hard-block Check again
 * always run. When a check does run: OTA first (once per
 * update id), then the app-config decision; the soft prompt
 * shows only right after such a check (effectively monthly).
 * Below the minimum build after force_update_after: a hard block
 * with Update now (link from config) and Check again.
 * Resume re-checks config only — an OTA reload never interrupts
 * a task in progress. Offline: cached config is re-evaluated
 * (a cached block stays blocked); no cache fails open.
 * Web has no gate (the web bundle is always current), and dev
 * builds skip it so local work is never blocked.
 */

const CONFIG_CACHE_KEY = 'annalakshmi.forceUpdateConfigCache.v1';
const SOFT_SHOWN_KEY = 'annalakshmi.forceUpdateSoftShownDate';

const GATE_ENABLED = Platform.OS !== 'web' && !__DEV__;

type GateDecision = Exclude<ForceUpdateDecision, { kind: 'ok' }>;

export function ForceUpdateGate(
  { children }: { children: React.ReactNode }) {
  const [phase, setPhase] = React.useState<
    'checking' | 'open' | 'hard'>(GATE_ENABLED ? 'checking' : 'open');
  const [hard, setHard] = React.useState<GateDecision | null>(null);
  const [soft, setSoft] = React.useState<GateDecision | null>(null);
  const [checkingAgain, setCheckingAgain] = React.useState(false);
  const [note, setNote] = React.useState<string | undefined>();
  const openedOnce = React.useRef(!GATE_ENABLED);
  const running = React.useRef(false);
  const mounted = React.useRef(true);

  const applyDecision = React.useCallback(
    async (decision: ForceUpdateDecision, showSoft: boolean) => {
      if (!mounted.current) return;
      setNote(undefined);
      if (decision.kind === 'hard') {
        setHard(decision);
        setSoft(null);
        setPhase('hard');
        return;
      }
      setHard(null);
      openedOnce.current = true;
      setPhase('open');
      if (decision.kind !== 'soft' || !showSoft) {
        setSoft(null);
        return;
      }
      const lastShown = await storage.getItemAsync(SOFT_SHOWN_KEY);
      if (!mounted.current) return;
      if (shouldShowSoftPrompt(lastShown, new Date())) {
        // Record when shown, not when dismissed, so closing the
        // app on the prompt does not re-prompt the same day.
        void storage.setItemAsync(
          SOFT_SHOWN_KEY, localDateKey(new Date()));
        setSoft(decision);
      } else {
        setSoft(null);
      }
    }, []);

  const evaluateConfig = React.useCallback(
    async (showSoft: boolean): Promise<ForceUpdateDecision> => {
      const fetched = await fetchAppConfig();
      if (fetched && typeof fetched === 'object'
        && !Array.isArray(fetched)) {
        void storage.setItemAsync(CONFIG_CACHE_KEY, JSON.stringify({
          fetched_at: new Date().toISOString(), config: fetched,
        }));
        void storage.setItemAsync(
          LAST_UPDATE_CHECK_KEY, new Date().toISOString());
      }
      const cached = fetched ? null : parseCachedForceUpdateConfig(
        await storage.getItemAsync(CONFIG_CACHE_KEY));
      const decision = resolveForceUpdateDecision({
        platform: Platform.OS,
        build: NATIVE_BUILD,
        fetchedConfig: fetched,
        cachedConfig: cached,
      });
      await applyDecision(decision, showSoft);
      return decision;
    }, [applyDecision]);

  // Monthly gate: is an automatic check due? Reads only local
  // storage, so a not-due launch opens with no network/spinner
  // wait beyond the storage read.
  const checkDue = React.useCallback(async (): Promise<boolean> => {
    const [lastCheckAt, cachedText] = await Promise.all([
      storage.getItemAsync(LAST_UPDATE_CHECK_KEY),
      storage.getItemAsync(CONFIG_CACHE_KEY),
    ]);
    return shouldCheckForUpdates({
      lastCheckAt, platform: Platform.OS, build: NATIVE_BUILD,
      cachedConfig: parseCachedForceUpdateConfig(cachedText),
    });
  }, []);

  // Not due: apply the cached decision only (hard stays hard,
  // no soft prompt without a fresh check).
  const applyCachedDecision = React.useCallback(async () => {
    const cached = parseCachedForceUpdateConfig(
      await storage.getItemAsync(CONFIG_CACHE_KEY));
    await applyDecision(resolveForceUpdateDecision({
      platform: Platform.OS, build: NATIVE_BUILD,
      fetchedConfig: null, cachedConfig: cached,
    }), false);
  }, [applyDecision]);

  // Launch: OTA first, before sign-in/Home mounts. If an update
  // reloads, this component remounts in the new bundle and the
  // once-per-id guard stops a second reload for the same update.
  React.useEffect(() => {
    mounted.current = true;
    if (!GATE_ENABLED) return () => { mounted.current = false; };
    void (async () => {
      running.current = true;
      try {
        if (!(await checkDue())) {
          await applyCachedDecision();
          return;
        }
        // Normally the reload restarts the app and this never
        // continues; if it returns without restarting, evaluate
        // anyway rather than trapping launch on the spinner.
        await checkDownloadAndReloadOtaOnce();
        await evaluateConfig(true);
      } catch {
        // The gate itself must never trap launch on an error:
        // offline/no-cache already fails open in evaluateConfig.
        if (mounted.current && !openedOnce.current) {
          openedOnce.current = true;
          setPhase('open');
        }
      } finally {
        running.current = false;
      }
    })();
    return () => { mounted.current = false; };
  }, [applyCachedDecision, checkDue, evaluateConfig]);

  // Resume: same monthly gate; when due, re-check config only.
  // No OTA reload here — the person may be mid-task.
  React.useEffect(() => {
    if (!GATE_ENABLED) return;
    const subscription = AppState.addEventListener(
      'change', (next) => {
        if (next !== 'active' || running.current) return;
        running.current = true;
        void (async () => {
          if (await checkDue()) await evaluateConfig(true);
        })()
          .catch(() => { /* keep the current screen on error */ })
          .finally(() => { running.current = false; });
      });
    return () => subscription.remove();
  }, [checkDue, evaluateConfig]);

  const openUpdateLink = React.useCallback(
    async (decision: GateDecision) => {
      if (!decision.updateUrl) {
        setNote('The update link is not available right now. '
          + 'Please update Annalakshmi from '
          + (Platform.OS === 'ios'
            ? 'TestFlight or the App Store.'
            : 'Google Play.'));
        return;
      }
      try {
        await Linking.openURL(decision.updateUrl);
      } catch {
        setNote('Could not open the update link. Please update '
          + 'Annalakshmi from '
          + (Platform.OS === 'ios'
            ? 'TestFlight or the App Store.'
            : 'Google Play.'));
      }
    }, []);

  // Check again is only on the hard block, where nothing is
  // mid-task, so the OTA-first step is safe to repeat here.
  const checkAgain = React.useCallback(async () => {
    if (checkingAgain) return;
    setCheckingAgain(true);
    setNote(undefined);
    try {
      await checkDownloadAndReloadOtaOnce();
      const decision = await evaluateConfig(false);
      if (decision.kind === 'hard' && mounted.current) {
        setNote('Still on build ' + decision.build + '. Please '
          + 'install the update, then open Annalakshmi again.');
      }
    } catch {
      if (mounted.current) {
        setNote('Could not check right now. '
          + 'Please check your connection and try again.');
      }
    } finally {
      if (mounted.current) setCheckingAgain(false);
    }
  }, [checkingAgain, evaluateConfig]);

  if (!GATE_ENABLED) return <>{children}</>;

  if (phase === 'checking' && !openedOnce.current) {
    return (
      <View style={styles.screen}>
        <LogoHeader compact={false} />
        <ActivityIndicator color={colors.purple} size="large" />
        <Text style={typography.small}>Checking for updates…</Text>
      </View>
    );
  }

  const hardScreen = hard ? (
    <ScrollView contentContainerStyle={styles.scroll}>
      <View style={styles.card} accessibilityViewIsModal>
        <LogoHeader />
        <Text style={typography.title} accessibilityRole="header">
          Update Annalakshmi to continue
        </Text>
        <Text style={typography.body}>
          This version is too old to use safely. Please install
          build {hard.minBuild} or newer. Your account and family
          details stay as they are.
        </Text>
        {note ? <Notice message={note} tone="error" /> : null}
        <Button title="Update now" icon="download"
          onPress={() => void openUpdateLink(hard)} />
        <Button title="Check again" variant="secondary"
          loading={checkingAgain}
          onPress={() => void checkAgain()} />
        <Text style={typography.small}>
          Version {APP_VERSION}
          {NATIVE_BUILD !== null ? ` · Build ${NATIVE_BUILD}` : ''}
        </Text>
      </View>
    </ScrollView>
  ) : null;

  // Hard block at launch: sign-in/Home never mount. A hard block
  // that appears on resume overlays the app instead, so work in
  // progress is preserved underneath if the block lifts.
  if (phase === 'hard' && !openedOnce.current) {
    return <View style={styles.screen}>{hardScreen}</View>;
  }

  return (
    <>
      {children}
      <Modal visible={phase === 'hard'} transparent
        animationType="fade" onRequestClose={() => {}}>
        <View style={styles.backdrop}>{hardScreen}</View>
      </Modal>
      <Modal visible={Boolean(soft) && phase === 'open'} transparent
        animationType="fade"
        onRequestClose={() => setSoft(null)}>
        <View style={styles.backdrop}>
          <ScrollView contentContainerStyle={styles.scroll}>
            <View style={styles.card} accessibilityViewIsModal>
              <LogoHeader />
              <Text style={typography.title}
                accessibilityRole="header">
                A newer Annalakshmi is ready
              </Text>
              <Text style={typography.body}>
                {soft?.belowMin
                  ? 'Please update by '
                    + formatForceUpdateDate(soft.forceUpdateAfter)
                    + '. After that, this version will stop working.'
                  : 'Update when you can to get the latest fixes.'}
              </Text>
              {note ? <Notice message={note} tone="error" /> : null}
              <Button title="Update now" icon="download"
                onPress={() => {
                  if (soft) void openUpdateLink(soft);
                }} />
              <Button title="Later" variant="ghost"
                onPress={() => { setNote(undefined); setSoft(null); }} />
              <Text style={typography.small}>
                Version {APP_VERSION}
                {NATIVE_BUILD !== null
                  ? ` · Build ${NATIVE_BUILD}` : ''}
              </Text>
            </View>
          </ScrollView>
        </View>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1, alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.cream, padding: spacing.lg,
    gap: spacing.md,
  },
  backdrop: {
    flex: 1, backgroundColor: 'rgba(33, 22, 49, 0.45)',
    justifyContent: 'center',
  },
  scroll: {
    flexGrow: 1, justifyContent: 'center', padding: spacing.lg,
  },
  card: {
    backgroundColor: colors.surface, borderRadius: radius.lg,
    padding: spacing.lg, gap: spacing.md, ...shadow,
  },
});
