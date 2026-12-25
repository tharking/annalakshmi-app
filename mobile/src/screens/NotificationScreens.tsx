import React, { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { AppNotification } from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, Notice,
  Screen, TextLink, ToggleRow,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { colors, spacing, typography } from '../theme';
import { registerForPushNotifications } from '../utils/push';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Deep link from a notification (or a push tap) into the app. */
export function openNotificationTarget(
  navigation: Nav, notification: AppNotification,
) {
  const route = notification.deep_link?.route;
  const params = notification.deep_link?.params ?? {};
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
  const inbox = useAsync(() => api.myNotifications(), []);
  const prefs = useAsync(() => api.notificationPreferences(), []);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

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
    <Screen>
      <Text style={typography.title}>Notifications</Text>
      <Text style={typography.small}>
        The same messages we send on WhatsApp, with the same
        buttons. Answer here or on WhatsApp, either one counts.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {unread > 0 ? (
        <TextLink title={`Mark all ${unread} read`}
          onPress={() => void (async () => {
            await api.markAllNotificationsRead();
            await inbox.reload();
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
            <TextLink title="Open"
              onPress={() => void open(item)} />
          )}
        </Card>
      ))}
      <Card>
        <Text style={typography.heading}>Push notifications</Text>
        <Text style={typography.small}>
          Push is separate from WhatsApp messages. The inbox above
          always stays. On the web, push starts with the iPhone and
          Android apps.
        </Text>
        <ToggleRow label="Push notifications"
          value={prefs.data?.push_enabled ?? true}
          onChange={(value) => void (async () => {
            try {
              await api.setNotificationPreferences(value);
              if (value) await registerForPushNotifications();
              await prefs.reload();
            } catch (e) {
              setError(e instanceof Error ? e.message
                : 'Could not save that. Please try again.');
            }
          })()} />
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
