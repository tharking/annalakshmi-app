import React, { useEffect, useState } from 'react';
import { Linking, Platform, Text } from 'react-native';
import { Button, Notice } from '../components/ui';
import { typography } from '../theme';
import { fetchAppConfig } from '../utils/release';
import type { AppConfig } from '../utils/releaseLogic';

/** Use the release's store destinations. Never send invite credentials to stores. */
export function InviteInstallOptions({ saved = false, onSave, disabled }: {
  saved?: boolean;
  onSave?: () => void;
  disabled?: boolean;
}) {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let mounted = true;
    if (Platform.OS === 'web') {
      void fetchAppConfig().then((value) => { if (mounted) setConfig(value); });
    }
    return () => { mounted = false; };
  }, []);
  const android = config?.android_update_url;
  const ios = config?.ios_update_url;
  const play = android && /^https:\/\/play\.google\.com\//i.test(android) ? android : null;
  const apple = ios && /^(https:\/\/(apps\.apple\.com|testflight\.apple\.com)|itms-beta:\/\/beta\.itunes\.apple\.com)\//i.test(ios) ? ios : null;
  if (!apple && !play) return null;
  if (onSave) {
    return <Button title="Save invite and install the app" variant="secondary"
      disabled={disabled} onPress={onSave} />;
  }
  const open = (url: string) => {
    setFailed(false);
    void Linking.openURL(url).catch(() => setFailed(true));
  };
  return (
    <>
      <Text style={typography.small}>
        {saved
          ? 'Your invite is saved. Install the app and sign in with the same number to confirm there.'
          : 'To keep this invite, sign in here first and choose the app on the confirmation screen. If you install now, reopen the original link.'}
      </Text>
      {play ? <Button title="Get the Android app" variant="secondary"
        onPress={() => open(play)} /> : null}
      {apple ? <Button title="Get the iPhone app" variant="secondary"
        onPress={() => open(apple)} /> : null}
      {failed ? <Notice tone="error" message="Could not open the store. You can continue here." /> : null}
    </>
  );
}
