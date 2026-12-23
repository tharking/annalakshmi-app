import { Share } from 'react-native';

/** Copy text on web (Share is unsupported there); true when copied. */
export async function copyText(text: string): Promise<boolean> {
  const nav = (globalThis as {
    navigator?: { clipboard?: { writeText: (t: string) => Promise<void> } };
  }).navigator;
  try {
    if (nav?.clipboard?.writeText) {
      await nav.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through */ }
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return false;
    const ta = doc.createElement('textarea');
    ta.value = text; doc.body.appendChild(ta); ta.select();
    const ok = doc.execCommand('copy'); ta.remove(); return ok;
  } catch { return false; }
}

/** Share, with a copy-text fallback where Share is unsupported (web).
 * One share action per invite/link: no separate duplicate Copy button. */
export async function shareOrCopy(
  text: string,
): Promise<'shared' | 'copied' | 'failed'> {
  try {
    await Share.share({ message: text });
    return 'shared';
  } catch {
    return (await copyText(text)) ? 'copied' : 'failed';
  }
}
