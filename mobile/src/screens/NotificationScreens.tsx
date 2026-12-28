import React, { useCallback, useEffect, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { AppNotification } from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, Notice,
  Screen, TextLink, ToggleRow,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { colors, spacing, typography } from '../theme';
import {
  isPushRegistrationError, pushPermissionStep,
  registerForPushNotifications,
} from '../utils/push';
import {
  openAppSettings, PERMISSION_DENIED, PERMISSION_RATIONALE,
  type PermissionStep,
} from '../utils/permissions';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Deep link from a notification (or a push tap) into the app. */
export function openNotificationTarget(
  navigation: Nav, notification: AppNotification,
) {
  openDeepLinkTarget(navigation, notification.deep_link);
}

/** Same routing from a bare deep_link (push tap payload carries
 * {route, params} without the inbox row). Unknown routes land
 * on the Notifications inbox. */
export function openDeepLinkTarget(
  navigation: Nav,
  deepLink?: { route?: string; params?: Record<string, unknown> },
) {
  const route = deepLink?.route;
  const params = deepLink?.params ?? {};
  if (route === 'signups') {
    navigation.navigate('Tabs', {
      screen: 'Shifts',
      params: {
        filter: (params.filter as 'needs' | 'mine' | 'open' | 'cook')
          ?? 'mine',
        resetAt: Date.now(),
      },
    });
  } else if (route === 'family_profile') {
    navigation.navigate('FamilyProfile');
  } else if (route === 'manage') {
    navigation.navigate('Tabs', { screen: 'Manage' });
  } else if (route === 'profile') {
    navigation.navigate('Tabs', { screen: 'Profile' });
  } else {
    navigation.navigate('Notifications');
  }
}

function whenLabel(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleDateString(undefined, {
    month: 'short', day: 'numeric',
  }) + ' · ' + date.toLocaleTimeString(undefined, {
    hour: 'numeric', minute: '2-digit',
  });
}

/** Notifications inbox: mirrors WhatsApp messages with the same
 * actions. Acting here or on WhatsApp resolves both (dedupe). */
export function NotificationsScreen() {
  const navigation = useNavigation<Nav>();
  const inbox = useAsync(() => api.myNotifications(), [],
    { pollMs: LIST_POLL_MS });
  const prefs = useAsync(() => api.notificationPreferences(), []);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [pushStep, setPushStep] = useState<PermissionStep | undefined>();
  const refreshPushStep = useCallback(async () => {
    setPushStep(await pushPermissionStep());
  }, []);
  useEffect(() => { void refreshPushStep(); }, [refreshPushStep]);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [markingAll, setMarkingAll] = useState(false);

  const act = async (item: AppNotification, action: string) => {
    setBusyId(item.id); setError(undefined); setNotice(undefined);
    try {
      const result = await api.notificationAction(item.id, action);
      setNotice(result.already_done
        ? 'Already handled. Nothing more to do.'
        : 'Done. Thank you.');
      await inbox.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'That did not go through. Please try again.');
      await inbox.reload();
    } finally { setBusyId(undefined); }
  };

  const open = async (item: AppNotification) => {
    if (!item.read) {
      try { await api.markNotificationRead(item.id); } catch { /* read state is best-effort */ }
    }
    openNotificationTarget(navigation, item);
  };

  const items = inbox.data?.notifications ?? [];
  const unread = inbox.data?.unread_count ?? 0;
  return (
    <Screen onRefresh={() => void inbox.reload()}
      refreshing={inbox.refreshing}>
      <Text style={typography.title}>Notifications</Text>
      <Text style={typography.small}>
        The same messages we send on WhatsApp, with the same
        buttons. Answer here or on WhatsApp, either one counts.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {unread > 0 ? (
        <Button title={`Mark all as read (${unread})`}
          loading={markingAll}
          onPress={() => void (async () => {
            setMarkingAll(true); setError(undefined);
            try {
              await api.markAllNotificationsRead();
              await inbox.reload();
            } catch (e) {
              setError(e instanceof Error ? e.message
                : 'That did not go through. Please try again.');
            } finally { setMarkingAll(false); }
          })()} />
      ) : null}
      {inbox.loading && !inbox.data ? <Loading /> : null}
      {inbox.error && !inbox.data ? (
        <ErrorState message={inbox.error}
          onRetry={() => void inbox.reload()} />
      ) : null}
      {!inbox.loading && items.length === 0 ? (
        <EmptyState title="No notifications yet"
          message="Signup offers, reminders and family updates will appear here." />
      ) : null}
      {items.map((item) => (
        <Card key={item.id}>
          <Pressable accessibilityRole="button"
            accessibilityLabel={`${item.title}${item.read ? '' : ', unread'}`}
            onPress={() => void open(item)}>
            <View style={styles.rowBetween}>
              <Text style={[typography.heading, styles.flex]}>
                {item.title}
              </Text>
              {!item.read ? <View style={styles.unreadDot} /> : null}
            </View>
            <Text style={typography.small}>{whenLabel(item.created_at)}</Text>
            {item.body ? (
              <Text style={typography.body}>{item.body}</Text>
            ) : null}
          </Pressable>
          {item.actioned ? (
            <Chip label={`Done${item.action_channel === 'whatsapp'
              ? ' on WhatsApp' : ''}`} tone="confirmed" />
          ) : item.actions.length ? (
            <View style={styles.actions}>
              {item.actions.map((a, index) => (
                <Button key={a.action} title={a.label}
                  variant={index === 0 ? 'primary' : 'secondary'}
                  loading={busyId === item.id}
                  onPress={() => void act(item, a.action)} />
              ))}
            </View>
          ) : (
            <TextLink title={item.deep_link?.route === 'signups'
              ? 'View Signup' : 'Open'}
              onPress={() => void open(item)} />
          )}
        </Card>
      ))}
      <Card>
        <Text style={typography.heading}>Push notifications</Text>
        <Text style={typography.small}>
          {Platform.OS === 'web'
            ? 'Push starts with the iPhone and Android apps. '
              + 'On the web, this inbox and WhatsApp messages '
              + 'carry the same buttons.'
            : PERMISSION_RATIONALE.notifications}
        </Text>
        {Platform.OS === 'web' ? null : pushStep === 'settings' ? (
          <>
            <Text style={typography.body}>
              {PERMISSION_DENIED.notifications}
            </Text>
            <Button title="Open phone settings" variant="secondary"
              onPress={() => void openAppSettings()} />
            <TextLink title="I allowed it — check again"
              onPress={() => void refreshPushStep()} />
          </>
        ) : (
          <ToggleRow label="Push notifications"
            description={pushStep === 'granted'
              ? 'On for this phone.'
              : prefs.data?.push_enabled
                ? 'On by default. Allow notifications to '
                  + 'receive them on this phone.'
                : 'Off. Turn this on to get signup offers '
                  + 'and reminders on this phone.'}
            value={Boolean(prefs.data?.push_enabled)
              && pushStep === 'granted'}
            onChange={(value) => void (async () => {
              setError(undefined);
              try {
                if (!value) {
                  await api.setNotificationPreferences(false);
                  await prefs.reload();
                  return;
                }
                // Just-in-time: this tap is the permission moment.
                const result = await registerForPushNotifications(
                  { prompt: true });
                await refreshPushStep();
                if (result === 'registered'
                  || result === 'no_project') {
                  await api.setNotificationPreferences(true);
                  setNotice(result === 'registered'
                    ? 'Push is on for this phone.'
                    : 'Push is on. It starts working with the '
                      + 'installed app.');
                } else if (result === 'unsupported') {
                  setNotice('Push starts with the iPhone and '
                    + 'Android apps. This inbox still works.');
                } else if (isPushRegistrationError(result)) {
                  // Setup failed (token/backend), permission was
                  // not denied: say so plainly and leave the
                  // saved push preference exactly as it was, so
                  // a transient error never turns push off.
                  setError('Push could not be set up on this '
                    + 'phone just now. Your push setting was not '
                    + 'changed. Please try again in a bit.');
                } else {
                  // Denied at the prompt / OS settings: respect
                  // the OS no and do not claim push is on, but
                  // do not rewrite it as an in-app opt-out.
                  // Allowing notifications in phone settings
                  // later turns push on (preference stays on).
                  setError(PERMISSION_DENIED.notifications);
                }
                await prefs.reload();
              } catch (e) {
                setError(e instanceof Error ? e.message
                  : 'Could not save that. Please try again.');
              }
            })()} />
        )}
      </Card>
    </Screen>
  );
}

const styles = StyleSheet.create({
  rowBetween: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
  },
  flex: { flex: 1 },
  unreadDot: {
    width: 10, height: 10, borderRadius: 5,
    backgroundColor: colors.maroon,
  },
  actions: { gap: spacing.sm, marginTop: spacing.sm },
});
