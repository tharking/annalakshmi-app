/**
 * Phone numbers and one-time codes must never ride in a URL: copied
 * links, browser history, logs and referrers would all carry them
 * (issue #11). Navigation params stay in memory; anything sensitive
 * that arrives in a query string is stripped before it can persist.
 */
const SENSITIVE_PARAMS = ['phone', 'devCode', 'code', 'isTestNumber'];

export function stripSensitiveParams(url: string): string {
  const parsed = new URL(url, 'https://annalakshmi.invalid');
  let changed = false;
  for (const name of SENSITIVE_PARAMS) {
    if (parsed.searchParams.has(name)) {
      parsed.searchParams.delete(name);
      changed = true;
    }
  }
  if (!changed) return url;
  const path = parsed.pathname + parsed.search + parsed.hash;
  return url.startsWith('http') ? parsed.origin + path : path;
}

/** Web only: rewrite the address bar to a safe URL, no reload. */
export function replaceWebUrl(path: string): void {
  const loc = (globalThis as {
    location?: { pathname: string; search: string; hash: string };
    history?: { replaceState: (data: unknown, title: string, url: string) => void };
  });
  if (!loc.location || !loc.history) return;
  const current = loc.location.pathname + loc.location.search + loc.location.hash;
  if (current !== path) loc.history.replaceState(null, '', path);
}

/** Web only: strip sensitive query params from the current URL. */
export function stripSensitiveWebUrl(): void {
  const loc = (globalThis as {
    location?: { pathname: string; search: string; hash: string };
  }).location;
  if (!loc) return;
  replaceWebUrl(stripSensitiveParams(loc.pathname + loc.search + loc.hash));
}
