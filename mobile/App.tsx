import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { useFonts } from 'expo-font';
import { Ionicons } from '@expo/vector-icons';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AuthProvider } from './src/context/AuthContext';
import { ForceUpdateGate } from './src/components/ForceUpdateGate';
import { RootNavigator } from './src/navigation';
import { configurePushPresentation } from './src/utils/push';
import { reportClientError, trackAppOpen } from './src/utils/telemetry';

try { configurePushPresentation(); } catch { /* push never blocks launch */ }

class CrashBoundary extends React.Component<
  { children: React.ReactNode }, { error: Error | null }
> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) {
    // Telemetry Phase A: report to our own backend (scrubbed
    // server-side, opt-out respected). Fire-and-forget.
    reportClientError(error);
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <View style={styles.crash}>
        <Text style={styles.crashTitle}>Annalakshmi hit a problem</Text>
        <Text style={styles.crashBody}>
          The problem was reported to the organizers automatically.
          A screenshot still helps if it keeps happening.
        </Text>
        <Text selectable style={styles.crashDetail}>
          {this.state.error.message}
        </Text>
        <Pressable
          accessibilityRole="button"
          onPress={() => this.setState({ error: null })}
          style={styles.crashButton}
        >
          <Text style={styles.crashButtonText}>Try again</Text>
        </Pressable>
      </View>
    );
  }
}

const styles = StyleSheet.create({
  crash: { flex: 1, justifyContent: 'center', padding: 24, gap: 16 },
  crashTitle: { fontSize: 24, fontWeight: '700' },
  crashBody: { fontSize: 16 },
  crashDetail: { fontSize: 14 },
  crashButton: { alignSelf: 'flex-start', padding: 12 },
  crashButtonText: { fontSize: 16, fontWeight: '600' },
});

export default function App() {
  React.useEffect(() => { trackAppOpen(); }, []);
  // Inter bundled with the app (no runtime web-font request) and the
  // Ionicons font loaded on every platform, web included. System
  // font shows only while these load.
  useFonts({
    'Inter-Regular': require('./assets/fonts/Inter-Regular.ttf'),
    'Inter-SemiBold': require('./assets/fonts/Inter-SemiBold.ttf'),
    'Inter-Bold': require('./assets/fonts/Inter-Bold.ttf'),
    ...Ionicons.font,
  });
  return (
    <CrashBoundary>
    <SafeAreaProvider>
      <StatusBar style="dark" />
      {/* Native force-update gate runs before sign-in/Home
          mount; web passes straight through. */}
      <ForceUpdateGate>
        <AuthProvider>
          <RootNavigator />
        </AuthProvider>
      </ForceUpdateGate>
    </SafeAreaProvider>
    </CrashBoundary>
  );
}
