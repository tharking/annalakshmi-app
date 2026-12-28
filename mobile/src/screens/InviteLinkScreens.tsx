import React, { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { api, ApiError } from '../api/client';
import type {
  Id, InviteLink, InviteLinkRedeemResult, InviteLinkRoleIntent,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, ErrorState, Loading, Notice,
  Screen, ScreenHeader, TextField,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { formatDate } from '../utils/format';
import { inviteRoleLabel } from '../utils/inviteLink';
import { shareOrCopy } from '../utils/share';

/** This screen lives in the auth, onboarding and main stacks
 * (deep link must land wherever the visitor currently is), so
 * navigation is the minimal common shape. */
interface InviteNav {
  navigate: (name: string, params?: object) => void;
  goBack: () => void;
  canGoBack: () => boolean;
}

interface FilledInfo {
  contributorOpen: boolean;
  alternates: {
    shift_id: string; date: string; shelter_name: string;
    open_roles: string[];
  }[];
}

const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/** Public invite-link landing (Phase 4): date, shelters, total
 * meals, open roles, host family name. No address, phone, or
 * payment details -- the API never sends them. Pick a role,
 * sign in with a WhatsApp code if needed (the invite is kept
 * through sign-in and family setup), and land in the team. */
export function InviteLandingScreen(
  { route }: { route: { params?: { token?: string } } },
) {
  const navigation = useNavigation<InviteNav>();
  const {
    user, hasFamily, pendingInvite, setPendingInvite, refreshSession,
  } = useAuth();
  const token = route.params?.token ?? pendingInvite?.token ?? '';
  const landing = useAsync(
    () => api.inviteLinkLanding(token), [token]);
  const data = landing.data;
  const [role, setRole] = useState<string | undefined>(
    pendingInvite?.role);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [filled, setFilled] = useState<FilledInfo | undefined>();
  const [result, setResult] = useState<
    InviteLinkRedeemResult | undefined>();

  // Role choices: the link's intent when specific and open;
  // contributor when the intent role filled meanwhile; every
  // open role for an "any" link.
  const intent = data?.role_intent ?? 'any';
  const openRoles = data?.open_roles ?? [];
  const choices = !data ? []
    : intent !== 'any' && openRoles.includes(intent) ? [intent]
    : intent !== 'any' && openRoles.includes('contributor')
      ? ['contributor']
      : intent !== 'any' ? []
      : openRoles;
  useEffect(() => {
    if (choices.length && (!role || !choices.includes(role))) {
      setRole(choices[0]);
    }
    // choices is derived from landing data each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  const leave = () => {
    setPendingInvite(null);
    if (navigation.canGoBack()) navigation.goBack();
    else navigation.navigate(user ? 'Tabs' : 'SignIn');
  };

  const accept = async (picked?: string) => {
    const chosen = picked ?? role;
    if (!chosen) return;
    setError(undefined);
    if (!user) {
      // Keep the invite through WhatsApp-code sign-in and any
      // family setup; the root navigator returns here after.
      setPendingInvite({ token, role: chosen });
      navigation.navigate('SignIn');
      return;
    }
    if (!hasFamily) {
      setPendingInvite({ token, role: chosen });
      setError('Finish setting up your family first. This '
        + 'invite will still be here when you are done.');
      navigation.navigate('JoinProgram');
      return;
    }
    setBusy(true);
    try {
      const redeemed = await api.redeemInviteLink(token, chosen);
      setResult(redeemed);
      setFilled(undefined);
      setPendingInvite(null);
      await refreshSession();
    } catch (e) {
      if (e instanceof ApiError && e.code === 'role_filled') {
        const body = (e.body ?? {}) as Record<string, unknown>;
        setFilled({
          contributorOpen: Boolean(body.contributor_open),
          alternates: Array.isArray(body.alternates)
            ? body.alternates as FilledInfo['alternates'] : [],
        });
        setError(e.message);
        void landing.reload();
      } else if (e instanceof ApiError
        && (e.code?.startsWith('link_') || e.code === 'number_blocked')) {
        setPendingInvite(null);
        setError(e.message);
      } else {
        setError(errText(e, 'That did not go through. Please try again.'));
      }
    } finally { setBusy(false); }
  };

  if (result) {
    return (
      <Screen>
        <ScreenHeader eyebrow="Annalakshmi by Sewa Seattle"
          title="You are on the team" />
        <Card>
          <Text style={typography.body}>{result.detail}</Text>
          <Text style={typography.body}>
            {inviteRoleLabel(result.role)} · {result.shelter_name}
            {' · '}{formatDate(result.date)}
          </Text>
          <Text style={typography.small}>
            Delivery details, menu and supplies are now visible
            with your Signup.
          </Text>
          <Button title="See my Signups" onPress={() =>
            navigation.navigate('Tabs', {
              screen: 'Shifts', params: { filter: 'mine' },
            })} />
        </Card>
      </Screen>
    );
  }

  return (
    <Screen>
      <ScreenHeader eyebrow="Annalakshmi by Sewa Seattle"
        title="Join this Signup" />
      {landing.loading ? <Loading />
        : landing.error || !data
          ? <ErrorState
              message={landing.error
                ?? 'This invite link is not valid.'}
              onRetry={landing.reload} />
          : (
            <Card>
              <Text style={typography.heading}>
                {formatDate(data.date)}
              </Text>
              {data.shelters.map((shelter) => (
                <Text key={shelter.name} style={typography.body}>
                  {shelter.name} · {shelter.meals_needed} meals
                </Text>
              ))}
              <Text style={typography.body}>
                {data.total_meals} meals in total
              </Text>
              {data.host_family_name ? (
                <Text style={typography.small}>
                  Hosted by {data.host_family_name}
                </Text>
              ) : null}
              {data.label ? (
                <Text style={typography.small}>{data.label}</Text>
              ) : null}
              {data.status !== 'active' ? (
                <>
                  <Notice tone="error" message={
                    data.status === 'revoked'
                      ? 'This invite link has been turned off. '
                        + 'Please ask the organizer for a new link.'
                      : data.status === 'expired'
                        ? 'This invite link has expired. Please '
                          + 'ask the organizer for a new link.'
                        : 'This invite link has reached its limit. '
                          + 'Please ask the organizer for a new link.'} />
                  <Button title="Continue" onPress={leave} />
                </>
              ) : choices.length === 0 ? (
                <>
                  <Text style={typography.body}>
                    Every role for this Signup is filled. Thank
                    you for being willing to serve.
                  </Text>
                  <Button title="Continue" onPress={leave} />
                </>
              ) : (
                <>
                  <Text style={typography.heading}>Pick your role</Text>
                  {intent !== 'any'
                    && !openRoles.includes(intent) ? (
                      <Text style={typography.small}>
                        The {inviteRoleLabel(intent).toLowerCase()} role
                        is filled, but you can still join as a
                        contributor.
                      </Text>
                    ) : null}
                  <View style={{ flexDirection: 'row',
                    flexWrap: 'wrap', gap: 8 }}>
                    {choices.map((choice) => (
                      <Chip key={choice}
                        label={inviteRoleLabel(choice)}
                        selected={role === choice}
                        onPress={() => setRole(choice)} />
                    ))}
                  </View>
                  <Button
                    title={user
                      ? `Join as ${inviteRoleLabel(role).toLowerCase()}`
                      : 'Continue with WhatsApp code'}
                    disabled={!role || busy} loading={busy}
                    onPress={() => void accept()} />
                  {!user ? (
                    <Text style={typography.small}>
                      Sign in with a WhatsApp code, add your name
                      and family name, and you will land directly
                      in this Signup team.
                    </Text>
                  ) : null}
                  <Button title="Not now" variant="ghost"
                    onPress={leave} />
                </>
              )}
            </Card>
          )}
      {filled ? (
        <Card>
          <Text style={typography.heading}>Other ways to help</Text>
          {filled.contributorOpen ? (
            <Button title="Join as contributor" disabled={busy}
              loading={busy}
              onPress={() => void accept('contributor')} />
          ) : null}
          {filled.alternates.map((alt) => (
            <Pressable key={alt.shift_id}
              accessibilityRole="button"
              onPress={() => user && navigation.navigate('Tabs', {
                screen: 'Shifts', params: { date: alt.date },
              })}
              style={{ paddingVertical: 6, gap: 2 }}>
              <Text style={typography.body}>
                {formatDate(alt.date)} · {alt.shelter_name}
              </Text>
              <Text style={typography.small}>
                Open: {alt.open_roles.map(inviteRoleLabel).join(', ')
                  || 'none'}
              </Text>
            </Pressable>
          ))}
        </Card>
      ) : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}

const INTENT_CHOICES: InviteLinkRoleIntent[] = [
  'any', 'host', 'contributor', 'delivery',
];

async function shareInviteLink(link: InviteLink): Promise<string> {
  const lines = [
    'Join our Annalakshmi Signup team:',
    link.url ?? '',
    link.deep_link ? `In the app: ${link.deep_link}` : '',
  ].filter(Boolean);
  const outcome = await shareOrCopy(lines.join('\n'));
  return outcome === 'shared' ? 'Invite link shared.'
    : outcome === 'copied' ? 'Invite link copied.'
    : 'Sharing did not work here. Rotate the link to try again.';
}

/** Organizer share links for one Signup (Phase 4), inside the
 * invite dashboard area: create + share, list with status,
 * uses and redemptions, revoke, rotate. The raw link is shown
 * once at create/rotate; existing rows rotate for a fresh one. */
export function InviteLinksCard({ shiftId, future }: {
  shiftId: Id; future: boolean;
}) {
  const links = useAsync(
    () => api.shiftInviteLinks(shiftId), [shiftId]);
  const [intent, setIntent] =
    useState<InviteLinkRoleIntent>('any');
  const [label, setLabel] = useState('');
  const [maxUses, setMaxUses] = useState('10');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (
    fn: () => Promise<string>, confirm?: [string, string, string],
  ) => {
    if (confirm && !(await confirmAction(...confirm))) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      setNotice(await fn());
      await links.reload();
    } catch (e) {
      setError(errText(e, 'That did not go through.'));
    } finally { setBusy(false); }
  };

  const create = () => act(async () => {
    const parsed = Number.parseInt(maxUses, 10);
    const link = await api.createInviteLink(shiftId, {
      role_intent: intent,
      label: label.trim() || undefined,
      max_uses: Number.isFinite(parsed) && parsed > 0
        ? parsed : undefined,
    });
    setLabel('');
    return shareInviteLink(link);
  });

  return (
    <Card>
      <Text style={typography.heading}>Share invite link</Text>
      <Text style={typography.small}>
        One link for neighbours, friends and family. Anyone with
        it can see the date, shelters and open roles, then join
        the team after WhatsApp-code sign-in. Links expire in 7
        days or on the Signup date, whichever first.
      </Text>
      {future ? (
        <>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap',
            gap: 8 }}>
            {INTENT_CHOICES.map((choice) => (
              <Chip key={choice} label={inviteRoleLabel(choice)}
                selected={intent === choice}
                onPress={() => setIntent(choice)} />
            ))}
          </View>
          <TextField label="Label (optional)"
            placeholder="Mill Creek neighbours"
            value={label} onChangeText={setLabel} />
          <TextField label="Max uses (optional)" keyboardType="number-pad"
            value={maxUses} onChangeText={setMaxUses} />
          <Button title="Create and share link" disabled={busy}
            loading={busy} onPress={() => void create()} />
        </>
      ) : null}
      {links.loading ? <Loading />
        : links.error
          ? <ErrorState message={links.error}
              onRetry={links.reload} />
          : (links.data?.links ?? []).map((link) => (
            <View key={String(link.id)} style={{ gap: 4 }}>
              <Text style={typography.body}>
                {link.label || inviteRoleLabel(link.role_intent)}
                {' · '}{link.status}
                {' · '}{link.uses}/{link.max_uses} used
              </Text>
              <Text style={typography.small}>
                {inviteRoleLabel(link.role_intent)} · expires{' '}
                {formatDate(link.expires_at.slice(0, 10))}
                {link.created_by ? ` · by ${link.created_by}` : ''}
              </Text>
              {link.redemptions.map((row) => (
                <Text key={String(row.id)} style={typography.small}>
                  {row.family_name ?? 'A family'} · {row.outcome}
                  {row.role ? ` (${inviteRoleLabel(row.role)})` : ''}
                  {row.joined_program ? ' · new to the program' : ''}
                </Text>
              ))}
              <View style={{ flexDirection: 'row',
                flexWrap: 'wrap', gap: 8 }}>
                {link.status === 'active' ? (
                  <>
                    <Button title="Rotate and share"
                      variant="secondary" disabled={busy}
                      onPress={() => void act(async () => {
                        const rotated =
                          await api.rotateInviteLink(link.id);
                        return shareInviteLink(rotated);
                      }, ['Rotate this link?',
                        'The old link stops working right away. '
                        + 'Share the new one instead.',
                        'Rotate'])} />
                    <Button title="Revoke" variant="ghost"
                      disabled={busy}
                      onPress={() => void act(async () => {
                        await api.revokeInviteLink(link.id);
                        return 'Invite link revoked.';
                      }, ['Revoke this link?',
                        'Anyone holding it will no longer be '
                        + 'able to join through it.',
                        'Revoke'])} />
                  </>
                ) : null}
              </View>
            </View>
          ))}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Card>
  );
}
