import { Platform, Share } from 'react-native';
import type { Id, ThankYouPostPhoto } from '../api/types';
import { copyText } from './share';
import { thankYouPhotoFileName } from './thankYouPost';

/**
 * Share the thank-you caption + selected pics.
 *
 * expo-sharing shares one local file at a time and carries no
 * caption, so native sharing is: caption first (system share
 * sheet), then each selected pic in post order, downloaded to the
 * cache with expo-file-system. The caller confirms that sequence
 * first. On web, the Web Share API can carry caption + files
 * together when the browser supports it.
 *
 * expo-sharing is a native module: an older installed build that
 * predates it cannot load it, and a static import would crash the
 * queue on that build. It is therefore required lazily inside a
 * try/catch; when absent (or downloads fail) the fallback shares /
 * copies the caption and hands back the pic links to open and save
 * one by one, so selection is never cosmetic.
 */

export interface ThankYouShareResult {
  kind: 'shared' | 'caption-only' | 'fallback' | 'cancelled';
  message: string;
  /** Selected pics to open/save manually on the fallback path. */
  fallbackPhotos: ThankYouPostPhoto[];
}

interface SharingModule {
  isAvailableAsync: () => Promise<boolean>;
  shareAsync: (url: string, options?: {
    mimeType?: string; UTI?: string; dialogTitle?: string;
  }) => Promise<void>;
}

function loadSharing(): SharingModule | null {
  try {
    // Lazy + guarded: absent native module in an older build must
    // degrade to the fallback, never crash the editor.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require('expo-sharing') as SharingModule;
    return typeof mod?.shareAsync === 'function' ? mod : null;
  } catch {
    return null;
  }
}

const EXT_MIME: Record<string, { mime: string; uti: string }> = {
  jpg: { mime: 'image/jpeg', uti: 'public.jpeg' },
  jpeg: { mime: 'image/jpeg', uti: 'public.jpeg' },
  png: { mime: 'image/png', uti: 'public.png' },
  gif: { mime: 'image/gif', uti: 'com.compuserve.gif' },
  webp: { mime: 'image/webp', uti: 'org.webmproject.webp' },
  heic: { mime: 'image/heic', uti: 'public.heic' },
  heif: { mime: 'image/heif', uti: 'public.heif' },
};

const mimeFor = (fileName: string) =>
  EXT_MIME[fileName.split('.').pop() ?? ''] ?? EXT_MIME.jpg;

async function downloadToCache(
  url: string, fileName: string,
): Promise<string> {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const fs = require('expo-file-system') as {
    File?: {
      downloadFileAsync: (
        url: string, destination: unknown,
        options?: { idempotent?: boolean },
      ) => Promise<{ uri: string }>;
      new (...uris: unknown[]): unknown;
    };
    Paths?: { cache: unknown };
    cacheDirectory?: string | null;
    downloadAsync?: (
      url: string, fileUri: string,
    ) => Promise<{ uri: string; status?: number }>;
  };
  if (fs.File?.downloadFileAsync && fs.Paths?.cache) {
    const destination = new fs.File(fs.Paths.cache, fileName);
    const file = await fs.File.downloadFileAsync(
      url, destination, { idempotent: true });
    return file.uri;
  }
  if (fs.cacheDirectory && fs.downloadAsync) {
    const result = await fs.downloadAsync(
      url, `${fs.cacheDirectory}${fileName}`);
    if (result.status && result.status >= 400) {
      throw new Error(`Download failed (${result.status})`);
    }
    return result.uri;
  }
  throw new Error('File download is not available in this build.');
}

async function shareCaption(
  caption: string,
): Promise<'shared' | 'copied' | 'cancelled' | 'failed'> {
  try {
    const result = await Share.share({ message: caption });
    return result.action === Share.dismissedAction
      ? 'cancelled' : 'shared';
  } catch {
    return (await copyText(caption)) ? 'copied' : 'failed';
  }
}

const captionVerb = (r: string) =>
  (r === 'copied' ? 'Caption copied' : 'Caption shared');

/** Web: caption + files in one sheet where supported. */
async function shareOnWeb(
  caption: string, photos: ThankYouPostPhoto[], shiftId: Id,
): Promise<ThankYouShareResult | null> {
  const nav = (globalThis as {
    navigator?: {
      canShare?: (data: unknown) => boolean;
      share?: (data: unknown) => Promise<void>;
    };
  }).navigator;
  if (!nav?.share || !nav.canShare) return null;
  try {
    const files = await Promise.all(photos.map(async (photo, i) => {
      const blob = await (await fetch(photo.url)).blob();
      const name = thankYouPhotoFileName(shiftId, photo, i);
      return new File([blob], name,
        { type: blob.type || mimeFor(name).mime });
    }));
    const data = { text: caption, files };
    if (!nav.canShare(data)) return null;
    await nav.share(data);
    return {
      kind: 'shared', fallbackPhotos: [],
      message: `Caption and ${photos.length} pic`
        + `${photos.length === 1 ? '' : 's'} shared.`,
    };
  } catch (e) {
    if (e instanceof Error && e.name === 'AbortError') {
      return {
        kind: 'cancelled', fallbackPhotos: [],
        message: 'Sharing cancelled. Nothing was shared.',
      };
    }
    return null; // fall through to caption + pic links
  }
}

export async function shareThankYouPost(args: {
  shiftId: Id; caption: string; photos: ThankYouPostPhoto[];
}): Promise<ThankYouShareResult> {
  const { shiftId, caption } = args;
  // Consent is rechecked here as well as on save: only consented
  // pics can ever leave the app through this path.
  const photos = args.photos.filter((p) => p.consent_confirmed);

  if (!photos.length) {
    const result = await shareCaption(caption);
    if (result === 'cancelled') {
      return {
        kind: 'cancelled', fallbackPhotos: [],
        message: 'Sharing cancelled. Nothing was shared.',
      };
    }
    if (result === 'failed') {
      return {
        kind: 'fallback', fallbackPhotos: [],
        message: 'Sharing did not open. Select the message text '
          + 'to copy it manually.',
      };
    }
    return {
      kind: 'caption-only', fallbackPhotos: [],
      message: `${captionVerb(result)}. This post has no pics.`,
    };
  }

  if (Platform.OS === 'web') {
    const web = await shareOnWeb(caption, photos, shiftId);
    if (web) return web;
  }

  const fallback = async (reason: string):
    Promise<ThankYouShareResult> => {
    const result = await shareCaption(caption);
    if (result === 'cancelled') {
      return {
        kind: 'cancelled', fallbackPhotos: photos,
        message: 'Sharing cancelled. Nothing was shared.',
      };
    }
    return {
      kind: 'fallback', fallbackPhotos: photos,
      message: `${result === 'failed' ? 'Caption is ready to copy'
        : captionVerb(result)}. ${reason} Open each selected pic `
        + 'below to save it, in post order.',
    };
  };

  const sharing = Platform.OS === 'web' ? null : loadSharing();
  if (!sharing || !(await sharing.isAvailableAsync().catch(() => false))) {
    return fallback(
      'Pic sharing needs the updated app build (expo-sharing is '
      + 'not in this one yet).');
  }

  let localUris: string[];
  try {
    localUris = [];
    for (const [index, photo] of photos.entries()) {
      localUris.push(await downloadToCache(
        photo.url, thankYouPhotoFileName(shiftId, photo, index)));
    }
  } catch {
    return fallback('The selected pics could not be downloaded.');
  }

  const captionResult = await shareCaption(caption);
  if (captionResult === 'cancelled') {
    return {
      kind: 'cancelled', fallbackPhotos: [],
      message: 'Sharing cancelled before the pics. '
        + 'Nothing was shared.',
    };
  }
  if (captionResult === 'failed') {
    return {
      kind: 'fallback', fallbackPhotos: photos,
      message: 'Caption sharing did not open, so the pics were '
        + 'not shared either. Copy the message, then open each '
        + 'selected pic below to save it.',
    };
  }

  for (const [index, uri] of localUris.entries()) {
    const name = thankYouPhotoFileName(shiftId, photos[index], index);
    const { mime, uti } = mimeFor(name);
    await sharing.shareAsync(uri, {
      mimeType: mime, UTI: uti,
      dialogTitle: `Thank-you pic ${index + 1} of ${photos.length}`,
    });
  }
  return {
    kind: 'shared', fallbackPhotos: [],
    message: `${captionVerb(captionResult)}, then ${photos.length} `
      + `pic${photos.length === 1 ? '' : 's'} in post order. `
      + 'Paste the caption with the pics where you post.',
  };
}
