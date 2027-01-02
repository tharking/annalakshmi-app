import React, { useCallback, useEffect, useState } from 'react';
import {
  Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { AppNotification } from '../api/types';
import {
  AppIcon, Button, Card, Chip, EmptyState, ErrorState, Loading,
  LogoHeader, Notice, Screen, TextLink, ToggleRow,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { useAuth } from '../context/AuthContext';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type {
  MainStackParamList, VolunteerFilter,
} from '../navigation/types';
import { asSignupSection } from '../utils/signupDetailLink';
import { openSignup } from '../utils/openSignup';
import {
  asFamilySection, asShelterSection,
} from '../utils/detailLink';
import { colors, radius, shadow, spacing, typography } from '../theme';
import {
  isPushRegistrationError, pushPermissionStep,
  registerForPushNotifications,
} from '../utils/push';
import {
  openAppSettings, PERMISSION_DENIED, PERMISSION_RATIONALE,
  PUSH_EDUCATION, type PermissionStep,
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
  const shiftId = params.shift_id ?? params.shiftId;
  if ((route === 'signup_detail' || route === 'signups') && shiftId) {
    // Inbox/push link naming a Signup -> detail; naming an
    // action (section) -> detail with that action page on top.
    openSignup(navigation, String(shiftId), asSignupSection(
      typeof params.section === 'string' ? params.section : undefined));
  } else if (route === 'signups') {
    navigation.navigate('Tabs', {
      screen: 'Shifts',
      params: {
        filter: (['needs','mine','open'].includes(String(params.filter))
          ? params.filter as 'needs' | 'mine' | 'open' : 'mine'),
        // Exact Signup when the alert names one: month, expanded
        // highlighted card, not a filtered list to hunt through.
        ...(params.shift_id
          ? { shiftId: String(params.shift_id),
              date: params.date ? String(params.date) : undefined,
              from: 'your notifications' }
          : {}),
        resetAt: Date.now(),
      },
    });
  } else if (route === 'volunteers') {
    navigation.navigate('Volunteers', {
      filter: params.filter as VolunteerFilter | undefined,
    });
  } else if (route === 'family_detail' && params.family_id) {
    navigation.navigate('FamilyDetail', {
      familyId: String(params.family_id),
      section: asFamilySection(
        typeof params.section === 'string' ? params.section : undefined),
    });
  } else if (route === 'shelter_detail' && params.shelter_id) {
    navigation.navigate('ShelterDetail', {
      shelterId: String(params.shelter_id),
      section: asShelterSection(
        typeof params.section === 'string' ? params.section : undefined),
    });
  } else if (route === 'family_profile') {
    navigation.navigate('FamilyProfile');
  } else if (route === 'volunteer_hours') {
    navigation.navigate('VolunteerHours');
  } else if (route === 'manage') {
    navigation.navigate('Tabs', { screen: 'Manage' });
  } else if (route === 'profile') {
    navigation.navigate('Tabs', { screen: 'Profile' });
  } else {
    navigation.navigate('Notifications');
  }
}

/** One-time post-onboarding education before the OS prompt.
 * Allow is the only button that can trigger the system prompt;
 * Not now (including Android back) leaves push preference and
 * WhatsApp/inbox untouched. Navigation owns when this appears
 * and persists the choice through completePushEducation. */
export function PushEducationModal({ visible, busy, onAllow, onNotNow }: {
  visible: boolean;
  busy?: boolean;
  onAllow: () => void;
  onNotNow: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="fade"
      onRequestClose={busy ? undefined : onNotNow}>
      <View style={styles.educationBackdrop}>
        <ScrollView contentContainerStyle={styles.educationScroll}
          keyboardShouldPersistTaps="handled">
          <View style={styles.educationCard} accessibilityViewIsModal>
            <LogoHeader />
            <View style={styles.educationIcon}>
              <AppIcon name="notifications" size={30}
                color={colors.purple} />
            </View>
            <Text style={[typography.title, styles.educationTitle]}
              accessibilityRole="header">
              {PUSH_EDUCATION.title}
            </Text>
            <Text style={[typography.body, styles.educationBody]}>
              {PUSH_EDUCATION.body}
            </Text>
            <View style={styles.educationPoints}>
              {PUSH_EDUCATION.points.map((point) => (
                <View key={point} style={styles.educationPoint}>
                  <AppIcon name="checkmark-circle" size={22}
                    color={colors.success} />
                  <Text style={[typography.body, styles.flex]}>
                    {point}
                  </Text>
                </View>
              ))}
            </View>
            <Text style={[typography.small, styles.educationBody]}>
              {PUSH_EDUCATION.footer}
            </Text>
            <View style={styles.educationActions}>
              <Button title={PUSH_EDUCATION.allow} icon="notifications"
                loading={busy} onPress={onAllow} />
              <Button title={PUSH_EDUCATION.notNow} variant="ghost"
                disabled={busy} onPress={onNotNow} />
            </View>
          </View>
        </ScrollView>
      </View>
    </Modal>
  );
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
  const [busyId, setBusyId] = useState<string | undefined>();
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
            <TextLink title={item.deep_link?.route === 'signup_detail'
              || item.deep_link?.route === 'signups'
              ? 'View Signup'
              : item.deep_link?.route === 'volunteers'
                ? 'View volunteers' : 'Open'}
              onPress={() => void open(item)} />
          )}
        </Card>
      ))}
      <PushNotificationsCard />
    </Screen>
  );
}

/** Push toggle card, shared by the inbox and Profile > Notifications.
 * Permission is asked just-in-time on the toggle tap; a setup error
 * never rewrites the saved preference. */
export function PushNotificationsCard() {
  const prefs = useAsync(() => api.notificationPreferences(), []);
  const [pushStep, setPushStep] = useState<PermissionStep | undefined>();
  const refreshPushStep = useCallback(async () => {
    setPushStep(await pushPermissionStep());
  }, []);
  useEffect(() => { void refreshPushStep(); }, [refreshPushStep]);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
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
    </>
  );
}

/** Profile > Notifications: one page for how the app reaches you —
 * push on this phone plus WhatsApp messages. Sign-in codes always
 * arrive on WhatsApp either way. */
export function NotificationSettingsScreen() {
  const { currentProgram, hasFamily } = useAuth();
  const slug = currentProgram?.slug;
  const whatsapp = useAsync(
    () => (slug && hasFamily
      ? api.myWhatsAppMessages(slug) : Promise.resolve(undefined)),
    [slug, hasFamily]);
  const [whatsappEnabled, setWhatsappEnabled] =
    useState<boolean | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  return (
    <Screen>
      <Text style={typography.title}>Notifications</Text>
      <Text style={typography.small}>
        How Annalakshmi reaches you about Signup offers,
        confirmations and reminders.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <PushNotificationsCard />
      {hasFamily ? (
        <Card>
          <Text style={typography.heading}>WhatsApp messages</Text>
          <ToggleRow label="WhatsApp messages"
            description={whatsapp.loading
              ? 'Loading your WhatsApp setting...'
              : whatsapp.error
                ? 'Could not load your WhatsApp setting.'
                : 'Signup offers, confirmations and reminders on '
                  + 'WhatsApp. Turning this off stops those '
                  + 'messages, but sign-in codes still arrive. '
                  + 'Changes save as you tap.'}
            value={whatsappEnabled ?? whatsapp.data?.enabled ?? false}
            disabled={whatsapp.loading || Boolean(whatsapp.error)}
            onChange={(v) => void (async () => {
              if (!slug) return;
              const before = whatsappEnabled
                ?? whatsapp.data?.enabled ?? false;
              setWhatsappEnabled(v);
              setNotice(undefined); setError(undefined);
              try {
                const result = await api.setMyWhatsAppMessages(slug, v);
                setWhatsappEnabled(result.enabled);
                setNotice(result.enabled
                  ? 'WhatsApp messages are on.'
                  : 'WhatsApp messages are off.');
                await whatsapp.reload();
              } catch (e) {
                setWhatsappEnabled(before);
                setError(e instanceof Error ? e.message
                  : 'Could not save that. Please try again.');
              }
            })()} />
          {whatsapp.error ? (
            <Button title="Try again" variant="secondary"
              onPress={() => void whatsapp.reload()} />
          ) : null}
        </Card>
      ) : null}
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
  educationBackdrop: {
    flex: 1, backgroundColor: 'rgba(33, 22, 49, 0.48)',
  },
  educationScroll: {
    flexGrow: 1, justifyContent: 'center', padding: spacing.lg,
  },
  educationCard: {
    width: '100%', maxWidth: 520, alignSelf: 'center',
    backgroundColor: colors.surface, borderRadius: radius.lg,
    padding: spacing.lg, gap: spacing.md, ...shadow,
  },
  educationIcon: {
    width: 58, height: 58, borderRadius: 29,
    alignItems: 'center', justifyContent: 'center',
    alignSelf: 'center', backgroundColor: colors.purpleTint,
  },
  educationTitle: { textAlign: 'center' },
  educationBody: { textAlign: 'center' },
  educationPoints: { gap: spacing.sm },
  educationPoint: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
  },
  educationActions: { gap: spacing.sm },
});
