/** Auto-refresh gating for list screens (issue #82). Pure helpers so
 * the poll rules are script-testable without a renderer. */

/** Focused list screens refetch on this cadence. */
export const LIST_POLL_MS = 60_000;

export function shouldBackgroundRefresh(state: {
  focused: boolean;
  inFlight: boolean;
  appState: string;
}): boolean {
  return state.focused && !state.inFlight && state.appState === 'active';
}

/** A failed background refresh keeps good data on screen: no error
 * banner replaces it. With nothing loaded yet, the error shows. */
export function backgroundRefreshError(
  hasData: boolean, message: string,
): string | undefined {
  return hasData ? undefined : message;
}
