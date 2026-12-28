import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts } from '../theme';
import { AppIcon } from './ui';

/** Bell at the top-right of Home with the unread count badge.
 * Refetches on focus, polls while Home is focused, and refetches
 * on foreground (issue #82), so answering a notification clears
 * it and a new one appears without leaving Home. */
export function NotificationBell() {
  const navigation = useNavigation<
    NativeStackNavigationProp<MainStackParamList>>();
  // Badge is best-effort; the inbox shows errors. A failed
  // background refresh keeps the last count.
  const inbox = useAsync(() => api.myNotifications(), [],
    { pollMs: LIST_POLL_MS });
  const unread = inbox.data?.unread_count ?? 0;
  return (
    <Pressable accessibilityRole="button"
      accessibilityLabel={unread > 0
        ? `Notifications, ${unread} unread` : 'Notifications'}
      onPress={() => navigation.navigate('Notifications')}
      style={({ pressed }) => [styles.bell, pressed && styles.pressed]}>
      <AppIcon name="notifications-outline" size={26}
        color={colors.purple} />
      {unread > 0 ? (
        <View style={styles.badge}>
          <Text style={styles.badgeText}>
            {unread > 99 ? '99+' : unread}
          </Text>
        </View>
      ) : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bell: {
    width: 44, height: 44, borderRadius: 22,
    alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.surface,
    borderWidth: 1, borderColor: colors.hairline,
  },
  pressed: { opacity: 0.7 },
  badge: {
    position: 'absolute', top: 2, right: 2,
    minWidth: 20, height: 20, borderRadius: 10,
    paddingHorizontal: 5,
    alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.maroon,
  },
  badgeText: {
    fontFamily: fonts.bold, fontSize: 11, lineHeight: 14,
    color: '#FFFFFF',
  },
});
