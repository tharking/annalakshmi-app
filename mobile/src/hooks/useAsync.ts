import { useCallback, useEffect, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
/** Small data-loading hook: loading / error / data + reload for pull-to-retry. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const loadRef = useRef(load); loadRef.current = load;
  const reload = useCallback(async () => {
    // Keep existing data visible during reload: swapping to a spinner
    // unmounts notices/scroll and makes success look like failure.
    setRefreshing(true); setError(undefined);
    try { setData(await loadRef.current()); }
    catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.'); }
    finally { setLoading(false); setRefreshing(false); }
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void reload(); }, [reload, ...deps]);
  // Refetch when the screen regains focus (tab switch / back), so
  // queues and tab roots never show stale counts. First focus is
  // the mount load above, so it is skipped.
  const focusedOnce = useRef(false);
  useFocusEffect(useCallback(() => {
    if (!focusedOnce.current) { focusedOnce.current = true; return; }
    void reload();
  }, [reload]));
  return { data, error, loading, refreshing, reload };
}
