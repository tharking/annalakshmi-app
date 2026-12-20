import { useCallback, useEffect, useRef, useState } from 'react';
/** Small data-loading hook: loading / error / data + reload for pull-to-retry. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load); loadRef.current = load;
  const reload = useCallback(async () => {
    setLoading(true); setError(undefined);
    try { setData(await loadRef.current()); }
    catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.'); }
    finally { setLoading(false); }
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void reload(); }, [reload, ...deps]);
  return { data, error, loading, reload };
}
