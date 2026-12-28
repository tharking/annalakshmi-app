import { Linking, Platform } from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import {
  nextPermissionStep, type PermissionKind, type PermissionStep,
} from './permissionLogic';

export {
  PERMISSION_DENIED, PERMISSION_RATIONALE, PUSH_EDUCATION,
  type PermissionKind, type PermissionStep,
} from './permissionLogic';

/** Open this app's page in the phone Settings. The recovery path
 * when the OS will not show its prompt again. No-op on web, where
 * there is no app settings page to open. */
export async function openAppSettings(): Promise<void> {
  if (Platform.OS === 'web') return;
  try {
    await Linking.openSettings();
  } catch {
    // Settings could not open; the on-screen text already says
    // what to change, so there is nothing else useful to do.
  }
}

async function ensure(
  kind: PermissionKind,
  get: () => Promise<ImagePicker.PermissionResponse>,
  request: () => Promise<ImagePicker.PermissionResponse>,
): Promise<PermissionStep> {
  if (Platform.OS === 'web') {
    return nextPermissionStep(undefined, 'web', kind);
  }
  const current = await get();
  const step = nextPermissionStep(current, Platform.OS, kind);
  if (step !== 'request') return step;
  const asked = await request();
  return nextPermissionStep(asked, Platform.OS, kind) === 'granted'
    ? 'granted'
    : (asked.canAskAgain ? 'request' : 'settings');
}

/** Camera, asked only from the Take photo tap. */
export function ensureCameraPermission(): Promise<PermissionStep> {
  return ensure(
    'camera',
    () => ImagePicker.getCameraPermissionsAsync(),
    () => ImagePicker.requestCameraPermissionsAsync(),
  );
}

/** Photo library, only as a fallback: the system picker on current
 * iOS/Android needs no broad library permission, so callers launch
 * the picker first and only call this if that fails with a
 * permission error (older OS versions). */
export function ensurePhotoPermission(): Promise<PermissionStep> {
  return ensure(
    'photos',
    () => ImagePicker.getMediaLibraryPermissionsAsync(),
    () => ImagePicker.requestMediaLibraryPermissionsAsync(),
  );
}

export function isPermissionError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error);
  return /permission|denied|not authorized|unauthorized/i.test(message);
}
