import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { useFocusEffect } from '@react-navigation/native';
import {
  backgroundRefreshError, shouldBackgroundRefresh,
} from '../utils/autoRefresh';

/** Small data-loading hook: loading / error / data + reload for pull-to-retry.
 *
 * List screens opt into auto-refresh with `pollMs` (issue #82): while
 * the screen is focused and the app is active, data refetches on that
 * cadence and again when the app returns to the foreground. Background
 * refreshes are silent: no spinner, and a failure keeps the data
 * already on screen instead of replacing it with an error. Detail and
 * form screens do not opt in, so edits are never overwritten. */
export function useAsync<T>(
  load: () => Promise<T>, deps: unknown[] = [],
  options: { pollMs?: number } = {},
) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const loadRef = useRef(load); loadRef.current = load;
  const dataRef = useRef<T | undefined>(undefined);
  const inFlight = useRef(false);
  const rerunQueued = useRef(false);
  const focused = useRef(false);
  const pollMs = options.pollMs;

  const run = useCallback(async (silent: boolean): Promise<void> => {
    if (inFlight.current) {
      // A foreground/deps reload during a fetch must not be lost:
      // rerun once the current fetch settles. Poll ticks just skip.
      if (!silent) rerunQueued.current = true;
      return;
    }
    inFlight.current = true;
    if (!silent) { setRefreshing(true); setError(undefined); }
    try {
      const next = await loadRef.current();
      dataRef.current = next;
      setData(next);
      setError(undefined);
    } catch (e) {
      const message = e instanceof Error
        ? e.message : 'Something went wrong.';
      setError(silent
        ? backgroundRefreshError(dataRef.current !== undefined, message)
        : message);
    } finally {
      inFlight.current = false;
      setLoading(false);
      if (!silent) setRefreshing(false);
      if (rerunQueued.current) {
        rerunQueued.current = false;
        void run(false);
      }
    }
  }, []);

  const reload = useCallback(() => run(false), [run]);
  const backgroundReload = useCallback((foreground = false) => {
    if (shouldBackgroundRefresh({
      focused: focused.current,
      inFlight: inFlight.current,
      // The change event itself proves foreground; currentState may
      // lag it on some platforms.
      appState: foreground
        ? 'active' : (AppState.currentState ?? 'active'),
    })) void run(true);
  }, [run]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void reload(); }, [reload, ...deps]);
  // Refetch when the screen regains focus (tab switch / back), so
  // queues and tab roots never show stale counts. First focus is
  // the mount load above, so it is skipped.
  const focusedOnce = useRef(false);
  useFocusEffect(useCallback(() => {
    focused.current = true;
    if (!focusedOnce.current) {
      focusedOnce.current = true;
    } else {
      void reload();
    }
    if (!pollMs) {
      return () => { focused.current = false; };
    }
    const timer = setInterval(() => backgroundReload(), pollMs);
    const subscription = AppState.addEventListener(
      'change', (next) => {
        if (next === 'active') backgroundReload(true);
      });
    return () => {
      focused.current = false;
      clearInterval(timer);
      subscription.remove();
    };
  }, [reload, backgroundReload, pollMs]));
  return { data, error, loading, refreshing, reload };
}
