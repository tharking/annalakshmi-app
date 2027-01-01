import React, { useCallback, useEffect, useState } from 'react';
import { Platform, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as WebBrowser from 'expo-web-browser';
import { ApiError, api } from '../api/client';
import type {
  AccessSettings, ChannelConfig, ChannelTestResult, MetaConnectChannel,
  MetaConnectHealth, MetaConnectSelectPayload, MetaConnectSession,
  MetaConnectStatus, MetaPage, MetaWhatsAppAccount,
  MetaWhatsAppPhoneNumber,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, Screen, TextField, ToggleRow,
} from '../components/ui';
import { roleSummary, rolesOf, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { shareOrCopy } from '../utils/share';
import { absoluteSignupUrl } from '../utils/signupLink';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Current program + roles, with a persisted switcher. Shown on
 * Home/Profile so the selected program and role are always visible. */
export function ProgramSwitcher() {
  const navigation = useNavigation<Nav>();
  const { rolePrograms, currentProgram, setCurrentProgram } = useAuth();
  if (!currentProgram) return null;
  return (
    <Card>
      <Text style={typography.heading}>
        {currentProgram.brand_name ?? currentProgram.name}
        {currentProgram.city ? ` · ${currentProgram.city}` : ''}
      </Text>
      {currentProgram.tagline
        ? <Text style={typography.small}>{currentProgram.tagline}</Text> : null}
      <Text style={typography.body}>Your role: {roleSummary(currentProgram)}</Text>
      {rolePrograms.length > 1 ? (
        <>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {rolePrograms.map((p) => (
              <Chip key={p.slug}
                label={`${p.brand_name ?? p.name} (${roleSummary(p)})`}
                selected={p.slug === currentProgram.slug}
                onPress={() => setCurrentProgram(p)} />
            ))}
          </View>
          <Button title="Switch program" variant="ghost"
            onPress={() => navigation.navigate('ProgramSelect')} />
        </>
      ) : null}
    </Card>
  );
}

export function isSupervisorOfCurrent(
  user: { supervised_program_slugs?: string[]; is_staff?: boolean } | null,
  programSlug?: string,
  program?: { roles?: string[]; my_role?: string | null } | null,
): boolean {
  if (!programSlug) return false;
  const roles = program ? rolesOf(program as never) : [];
  return Boolean(roles.includes('supervisor') || roles.includes('admin')
    || user?.is_staff
    || user?.supervised_program_slugs?.includes(programSlug));
}


/** Organizer numbers + blocked numbers. This card, on the
 * organizer's Manage > Setup > Program settings page, is the only place
 * either list changes. */
function AccessSettingsCard({ slug }: { slug: string }) {
  const access = useAsync(() => api.accessSettings(slug), [slug]);
  const [orgName, setOrgName] = useState('');
  const [orgPhone, setOrgPhone] = useState('');
  const [blockPhone, setBlockPhone] = useState('');
  const [betaPhone, setBetaPhone] = useState('');
  const [busy, setBusy] = useState(false);
  // The result shows in the card whose button was pressed.
  const [result, setResult] = useState<
    { card: string; ok: boolean; message: string } | undefined>();
  const act = async (
    card: 'organizers' | 'joining' | 'blocked' | 'beta', action: string,
    phone: string, done: string, name?: string) => {
    setBusy(true); setResult(undefined);
    try {
      await api.updateAccessSettings(slug, { action, phone, name });
      setResult({ card, ok: true, message: done });
      await access.reload();
      return true;
    } catch (e) {
      setResult({ card, ok: false, message: e instanceof Error
        ? e.message : 'That did not go through.' });
      return false;
    } finally { setBusy(false); }
  };
  const resultIn = (card: string) => (result?.card === card
    ? <Notice message={result.message}
        tone={result.ok ? 'success' : 'error'} /> : null);
  const data: AccessSettings | undefined = access.data;
  return (<>
    <Card>
      <Text style={typography.heading}>Organizer access</Text>
      <Text style={typography.small}>
        Only these numbers see the organizer view when they sign in.
        This is the only place organizer access changes.
      </Text>
      {access.loading ? <Loading />
        : access.error ? <ErrorState message={access.error}
            onRetry={access.reload} />
        : (data?.organizers ?? []).map((o) => (
          <View key={o.phone} style={{ gap: 4 }}>
            <Text style={typography.body}>
              {o.name || 'Organizer'} · {o.phone}
              {o.is_self ? ' · you' : ''}
            </Text>
            {!o.is_self ? (
              <Button title={`Remove ${o.name || o.phone}`}
                variant="ghost" disabled={busy}
                onPress={() => void (async () => {
                  if (await confirmAction(
                    'Remove organizer access?',
                    `${o.name || o.phone} will become volunteer only. `
                      + 'Their family and history stay.',
                    'Remove access')) {
                    await act('organizers', 'remove_organizer', o.phone,
                      'Organizer access removed.');
                  }
                })()} />
            ) : null}
          </View>
        ))}
      <TextField label="New organizer name (optional)" value={orgName}
        onChangeText={setOrgName} placeholder="e.g. Priya Sharma" />
      <TextField required label="New organizer mobile number" value={orgPhone}
        onChangeText={setOrgPhone} keyboardType="phone-pad"
        placeholder="Mobile number" />
      <Button title="Add organizer" loading={busy}
        onPress={() => void act(
          'organizers', 'add_organizer', orgPhone.trim(),
          'Organizer added. They see the organizer view when '
            + 'they sign in from that number.',
          orgName.trim() || undefined)
          .then((ok) => {
            if (ok) { setOrgName(''); setOrgPhone(''); }
          })} />
      {resultIn('organizers')}
    </Card>
    <Card>
      <Text style={typography.heading}>Who can join</Text>
      <ToggleRow
        label="Invite-only program"
        description={'Off: anyone who downloads the app can join. '
          + 'On: new volunteers need an organizer, family, or '
          + 'Signup invite. Existing members are unaffected.'}
        value={Boolean(data?.requires_organizer_invite)}
        disabled={busy || access.loading}
        onChange={(v) => void act(
          'joining', v ? 'require_invite_on' : 'require_invite_off', '',
          v ? 'Program is now invite-only.'
            : 'Anyone can join this program now.')} />
      {resultIn('joining')}
    </Card>
    <Card>
      <Text style={typography.heading}>Blocked numbers</Text>
      <Text style={typography.small}>
        A blocked number cannot sign up to host, join, or deliver,
        and is never invited automatically. Their family cannot bypass it
        with another number. They can still sign in and see history.
      </Text>
      {(data?.blocked_numbers ?? []).length === 0
        ? <Text style={typography.small}>No numbers blocked.</Text>
        : (data?.blocked_numbers ?? []).map((b) => (
          <View key={b.phone} style={{ gap: 4 }}>
            <Text style={typography.body}>{b.phone}</Text>
            <Button title={`Unblock ${b.phone}`} variant="ghost"
              disabled={busy}
              onPress={() => void act('blocked', 'unblock', b.phone,
                'Number unblocked.')} />
          </View>
        ))}
      <TextField required label="Mobile number to block" value={blockPhone}
        onChangeText={setBlockPhone} keyboardType="phone-pad"
        placeholder="Mobile number" />
      <Button title="Block number" variant="danger" loading={busy}
        onPress={() => void (async () => {
          if (await confirmAction('Block this number?',
            'It cannot host, join, or deliver signups, and will '
              + 'not be invited automatically.',
            'Block number')
            && await act('blocked', 'block', blockPhone.trim(),
              'Number blocked.')) setBlockPhone('');
        })()} />
      {resultIn('blocked')}
    </Card>
    <Card>
      <Text style={typography.heading}>Beta invite list</Text>
      <Text style={typography.small}>
        On the beta release, only these numbers (plus organizers)
        can sign in. Alpha is internal and production is open to
        everyone, so this list only gates beta.
      </Text>
      {(data?.beta_numbers ?? []).length === 0
        ? <Text style={typography.small}>No beta numbers yet.</Text>
        : (data?.beta_numbers ?? []).map((b) => (
          <View key={b.phone} style={{ gap: 4 }}>
            <Text style={typography.body}>{b.phone}</Text>
            <Button title={`Remove ${b.phone} from beta`} variant="ghost"
              disabled={busy}
              onPress={() => void act('beta', 'beta_remove', b.phone,
                'Removed from the beta list.')} />
          </View>
        ))}
      <TextField required label="Mobile number to invite to beta" value={betaPhone}
        onChangeText={setBetaPhone} keyboardType="phone-pad"
        placeholder="Mobile number" />
      <Button title="Add to beta list" loading={busy}
        onPress={() => void act('beta', 'beta_add', betaPhone.trim(),
          'Added to the beta list. They can sign in on the beta '
            + 'release now.')
          .then((ok) => { if (ok) setBetaPhone(''); })} />
      {resultIn('beta')}
      {(data?.audit ?? []).length ? (<>
        <Text style={typography.heading}>Recent changes</Text>
        {(data?.audit ?? []).slice(0, 5).map((a, i) => (
          <Text key={`${a.created_at}-${i}`} style={typography.small}>
            {a.action.replaceAll('_', ' ')} · {a.phone}
            {a.actor_name ? ` · by ${a.actor_name}` : ''}
          </Text>
        ))}
      </>) : null}
    </Card>
  </>);
}

/** Organizer: program settings, from Profile. */
export function ProgramSettingsScreen() {
  const navigation = useNavigation<Nav>();
  const { currentProgram, refreshPrograms } = useAuth();
  const [form, setForm] = useState({ name: '', brand_name: '', tagline: '',
    city: '', region: '', description: '', logo_url: '' });
  const [auto, setAuto] = useState({ enabled: true });
  const [testNumbers, setTestNumbers] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  useEffect(() => {
    if (currentProgram) {
      setForm({
        name: currentProgram.name ?? '',
        brand_name: currentProgram.brand_name ?? '',
        tagline: currentProgram.tagline ?? '',
        city: currentProgram.city ?? '',
        region: currentProgram.region ?? '',
        description: currentProgram.description ?? '',
        logo_url: currentProgram.logo_url ?? '',
      });
      setAuto({ enabled: currentProgram.auto_scheduling_enabled !== false });
      setTestNumbers((currentProgram.test_phone_numbers ?? []).join(', '));
    }
  }, [currentProgram]);

  if (!currentProgram) {
    return <Screen><EmptyState title="Join Annalakshmi first"
      message="Settings appear here once you have joined."
      actionTitle="Join Annalakshmi"
      onAction={() => navigation.navigate('JoinProgram')} /></Screen>;
  }
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = async () => {
    setBusy(true); setNotice(undefined); setError(undefined);
    try {
      await api.updateProgram(currentProgram.slug, {
        ...form,
        auto_scheduling_enabled: auto.enabled,
        test_phone_numbers: testNumbers.split(',')
          .map((n) => n.trim()).filter(Boolean),
      });
      await refreshPrograms();
      setNotice('Settings saved. Signup links now show the update.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save settings.');
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Program settings</Text>
      <AccessSettingsCard slug={currentProgram.slug} />
      <Card>
        <Text style={typography.heading}>Signup link for new families</Text>
        <Text style={typography.small} selectable>
          {absoluteSignupUrl(currentProgram.signup_url, currentProgram.slug)}
        </Text>
        <Text style={typography.small}>
          Share this link and families join themselves — no account
          needed before they start.
        </Text>
        <Button title="Share signup link" variant="secondary"
          onPress={() => {
            const url = absoluteSignupUrl(
              currentProgram.signup_url, currentProgram.slug);
            void shareOrCopy(
              `Join Annalakshmi and cook a meal for a local shelter: ${url}`)
              .then((r) => setNotice(r === 'copied'
                ? 'Signup link copied — paste it anywhere to share.'
                : r === 'shared' ? 'Signup link shared.'
                  : `Copy this signup link: ${url}`));
          }} />
      </Card>
      <TextField required label="Group name" value={form.name}
        onChangeText={(v) => set({ name: v })} />
      <TextField label="Brand name (optional, shown to volunteers)" value={form.brand_name}
        onChangeText={(v) => set({ brand_name: v })} />
      <TextField label="Tagline (optional)" value={form.tagline}
        onChangeText={(v) => set({ tagline: v })} />
      <TextField label="City (optional)" value={form.city}
        onChangeText={(v) => set({ city: v })} />
      <TextField label="Region (optional)" value={form.region}
        onChangeText={(v) => set({ region: v })} />
      <TextField label="Description (optional)" value={form.description} multiline
        onChangeText={(v) => set({ description: v })} />
      <TextField label="Logo URL (optional)" value={form.logo_url}
        onChangeText={(v) => set({ logo_url: v })} autoCapitalize="none" />
      <Card>
        <Text style={typography.heading}>Volunteer invitations</Text>
        <ToggleRow label="Volunteer invitations on"
          description="Off pauses all automatic Signup invites. Organizer invites still work."
          value={auto.enabled}
          onChange={(v) => setAuto((a) => ({ ...a, enabled: v }))} />
        <Text style={typography.small}>
          Daily auto invites top each future Signup with no host
          up to 3 pending invites, longest since last Signup
          first. Invites expire in 3 days, with reminders on
          day 1 and day 2.
        </Text>
      </Card>
      <Card>
        <Text style={typography.heading}>Test numbers</Text>
        <TextField label="Test numbers (optional, comma separated)"
          value={testNumbers} onChangeText={setTestNumbers}
          keyboardType="phone-pad" autoCapitalize="none" />
        <Text style={typography.small}>
          Listed numbers sign in with a prefilled code and no
          WhatsApp message. Warning: anyone who knows a listed
          number can sign in as it, so a listed organizer number
          exposes real data to anyone with the link. Keep the
          list empty in production unless you mean it.
        </Text>
      </Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Save" onPress={save} loading={busy} />
    </Screen>
  );
}

const SECRET_FIELDS = [
  ['whatsapp_access_token', 'WhatsApp access token'],
  ['whatsapp_app_secret', 'WhatsApp app secret'],
  ['whatsapp_webhook_verify_token', 'WhatsApp webhook verify token'],
  ['facebook_page_access_token', 'Facebook Page access token'],
  ['instagram_access_token', 'Instagram access token'],
] as const;

/** Deep link the backend Meta callback redirects back to. Must match
 * the app scheme in app.config.ts (annalakshmi). */
const META_CONNECT_REDIRECT = 'annalakshmi://meta-connect';

const META_NOT_CONFIGURED_NOTE =
  "One-tap connect is not set up yet. Nothing is broken: an organizer can finish Meta setup later, or use Advanced account settings below. Volunteers are not affected.";

/** Parse session_id/status/error out of the auth redirect URL
 * (annalakshmi://meta-connect?session_id=..&status=assets_pending). */
function parseMetaConnectRedirect(url: string): {
  sessionId?: string; status?: string; error?: string;
} {
  const params: Record<string, string> = {};
  const query = url.split('?')[1]?.split('#')[0] ?? '';
  for (const pair of query.split('&')) {
    if (!pair) continue;
    const [rawKey, ...rest] = pair.split('=');
    try {
      params[decodeURIComponent(rawKey)] =
        decodeURIComponent(rest.join('=').replace(/\+/g, ' '));
    } catch { /* keep the raw pair out; session fallback covers us */ }
  }
  return {
    sessionId: params.session_id || undefined,
    status: params.status || undefined,
    error: params.error || params.detail || undefined,
  };
}

function metaSessionError(session: MetaConnectSession): string | undefined {
  if (!session.error) return undefined;
  return typeof session.error === 'string'
    ? session.error : session.error.detail;
}

function metaHealthText(health: MetaConnectHealth | null | undefined):
  string | undefined {
  if (!health) return undefined;
  if (health.valid === false) {
    return 'Token check failed: it may be expired or revoked. Reconnect to refresh it.';
  }
  if (health.valid === true) {
    const expiry = health.expires_at
      ? `, expires ${health.expires_at.slice(0, 10)}` : '';
    return `Token verified${expiry}.`;
  }
  return undefined;
}

interface WhatsAppOption {
  key: string; account: MetaWhatsAppAccount;
  phone: MetaWhatsAppPhoneNumber; label: string;
}

/** Flatten WABAs x phone numbers into the selectable options. */
function whatsAppOptions(session: MetaConnectSession): WhatsAppOption[] {
  const options: WhatsAppOption[] = [];
  for (const account of session.assets?.whatsapp_accounts ?? []) {
    for (const phone of account.phone_numbers ?? []) {
      const parts = [
        phone.display_number ?? phone.verified_name ?? 'WhatsApp number',
        phone.verified_name && phone.display_number
          ? phone.verified_name : undefined,
        account.name ?? undefined,
        phone.status ?? undefined,
      ].filter(Boolean);
      options.push({
        key: `${account.waba_id}:${phone.id}`,
        account, phone, label: parts.join(' · '),
      });
    }
  }
  return options;
}

function pageLabel(page: MetaPage): string {
  const parts = [
    page.name ?? page.handle ?? 'Facebook Page',
    page.handle && page.name ? page.handle : undefined,
    page.instagram
      ? `Instagram @${page.instagram.username ?? 'linked'}` : undefined,
  ].filter(Boolean);
  return parts.join(' · ');
}

/**
 * Organizer: this program's own WhatsApp account and Facebook /
 * Instagram handles. Secrets are write-only — the server returns only
 * configured status + masked last 4, and blank means "leave unchanged".
 */
export function ChannelSettingsScreen() {
  const navigation = useNavigation<Nav>();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const { data, error, loading, reload } = useAsync(
    () => (slug ? api.channelConfig(slug) : Promise.resolve(undefined)), [slug]);
  const [form, setForm] = useState<Record<string, string | boolean>>({});
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const [testing, setTesting] = useState<string | undefined>();
  const [testResults, setTestResults] = useState<ChannelTestResult[]>([]);
  // One-tap Meta connect state (status, in-flight action, picker).
  const [metaStatus, setMetaStatus] = useState<MetaConnectStatus | undefined>();
  const [metaLoading, setMetaLoading] = useState(false);
  const [metaBusy, setMetaBusy] = useState<string | undefined>();
  const [metaNotice, setMetaNotice] = useState<string | undefined>();
  const [metaNoticeTone, setMetaNoticeTone] =
    useState<'info' | 'success'>('success');
  const [metaError, setMetaError] = useState<string | undefined>();
  const [setupNotes, setSetupNotes] = useState<string[]>([]);
  const [pendingSession, setPendingSession] =
    useState<MetaConnectSession | undefined>();
  const [selectedWhatsAppKey, setSelectedWhatsAppKey] =
    useState<string | undefined>();
  const [selectedPageId, setSelectedPageId] = useState<string | undefined>();
  const [connectInstagram, setConnectInstagram] = useState(true);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const refreshMetaStatus = useCallback(async () => {
    if (!slug) return;
    setMetaLoading(true);
    try {
      setMetaStatus(await api.metaConnectStatus(slug));
    } catch (e) {
      // Manual settings below stay usable even if status cannot load.
      setMetaError(e instanceof Error ? e.message
        : 'Could not load Meta connection status.');
    } finally { setMetaLoading(false); }
  }, [slug]);

  useEffect(() => {
    // A program switch drops any half-finished connect flow.
    setMetaStatus(undefined); setMetaNotice(undefined);
    setMetaError(undefined); setSetupNotes([]);
    setPendingSession(undefined); setSelectedWhatsAppKey(undefined);
    setSelectedPageId(undefined); setConnectInstagram(true);
    void refreshMetaStatus();
  }, [refreshMetaStatus]);

  useEffect(() => {
    if (data) {
      const next: Record<string, string | boolean> = {};
      for (const [key, value] of Object.entries(data)) {
        if (typeof value === 'string' || typeof value === 'boolean') next[key] = value;
        // Numeric guardrail settings (welcome message group size, thresholds,
        // observation window) edit as text, save back as numbers.
        else if (typeof value === 'number') next[key] = String(value);
      }
      // Documented defaults when the server omits them.
      if (next.whatsapp_trial_batch_size === undefined) {
        next.whatsapp_trial_batch_size = '10';
      }
      if (next.whatsapp_trial_opt_out_threshold_percent === undefined) {
        next.whatsapp_trial_opt_out_threshold_percent = '25';
      }
      if (next.whatsapp_opt_in_strictness === undefined) {
        next.whatsapp_opt_in_strictness = 'attestation_allowed';
      }
      if (next.whatsapp_trial_observation_hours === undefined) {
        next.whatsapp_trial_observation_hours = '24';
      }
      if (next.whatsapp_trial_block_report_threshold_count === undefined) {
        next.whatsapp_trial_block_report_threshold_count = '1';
      }
      if (next.whatsapp_trial_opt_out_threshold_count === undefined) {
        next.whatsapp_trial_opt_out_threshold_count = '2';
      }
      if (next.whatsapp_trial_invalid_threshold_count === undefined) {
        next.whatsapp_trial_invalid_threshold_count = '3';
      }
      setForm(next);
    }
  }, [data]);

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Account settings belong to a program. Choose where you serve first."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  if (loading) return <Screen><Loading /></Screen>;
  if (error) {
    return <Screen><ErrorState message={error} onRetry={reload} /></Screen>;
  }
  const text = (key: string) => String(form[key] ?? '');
  const set = (key: string, value: string | boolean) =>
    setForm((f) => ({ ...f, [key]: value }));
  const secretStatus = (key: string) => {
    const cfg = data as ChannelConfig | undefined;
    const configured = cfg?.[`${key}_configured` as keyof ChannelConfig];
    const masked = cfg?.[`${key}_masked` as keyof ChannelConfig];
    return configured ? `Configured (${String(masked ?? '••••')}). `
      + 'Leave blank to keep it, or type a new value to replace it.'
      : 'Not configured yet.';
  };
  // Trial-batch gates (docs/api.md): observation window + per-chunk
  // warning counts. Snapshotted onto new batches at creation, so
  // edits here never change an in-flight batch.
  const gateFields: [string, string, string][] = [
    ['whatsapp_trial_observation_hours', 'Observation window (hours)',
      'Continue stays locked this long after each trial chunk so replies/opt-outs can surface (default 24). 0 disables the lock. Sending early needs an explicit override with a reason.'],
    ['whatsapp_trial_block_report_threshold_count',
      'Warning: blocks/reports per chunk',
      'Warn when a chunk reaches this many block/report signals (default 1 — any). 0 disables this trigger.'],
    ['whatsapp_trial_opt_out_threshold_count',
      'Warning: program opt-outs/STOPs per chunk',
      'Warn when a chunk reaches this many program opt-outs/STOPs (default 2). 0 disables this trigger.'],
    ['whatsapp_trial_invalid_threshold_count',
      'Warning: invalid numbers per chunk',
      'Warn when a chunk reaches this many invalid numbers (default 3). 0 disables this trigger.'],
  ];
  const numericKeys = [
    'whatsapp_trial_batch_size',
    'whatsapp_trial_opt_out_threshold_percent',
    ...gateFields.map(([key]) => key),
  ];
  const save = async () => {
    setBusy(true); setNotice(undefined); setActionError(undefined);
    try {
      const body: Record<string, unknown> = { ...form };
      // Read-only identity fields are never sent back.
      delete body.id; delete body.program; delete body.last_updated_by;
      delete body.program_slug; delete body.last_updated_by_phone;
      for (const key of numericKeys) {
        if (form[key] === undefined || form[key] === '') continue;
        const value = Number(form[key]);
        if (!Number.isInteger(value) || value < 0) {
          throw new Error(
            `${key.replace(/_/g, ' ')} must be a whole number of 0 or more.`);
        }
        if (key === 'whatsapp_trial_batch_size' && value < 1) {
          throw new Error('Welcome message group size must be at least 1.');
        }
        if (key === 'whatsapp_trial_opt_out_threshold_percent' && value > 100) {
          throw new Error('Opt-out warning threshold must be 100% or less.');
        }
        body[key] = value;
      }
      for (const [key] of SECRET_FIELDS) {
        if (secrets[key]) body[key] = secrets[key];
      }
      await api.updateChannelConfig(currentProgram.slug, body);
      setSecrets({});
      setNotice('Account settings saved for this program.');
      await reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message
        : 'Could not save account settings.');
    } finally { setBusy(false); }
  };
  const runTest = async (account: 'whatsapp' | 'facebook' | 'instagram') => {
    const live = (data?.posting_mode ?? form.posting_mode) === 'live';
    const enabled = account === 'whatsapp' ? Boolean(form.whatsapp_enabled)
      : account === 'facebook' ? Boolean(form.facebook_enabled)
        : Boolean(form.instagram_enabled);
    // A live social test publishes a public post: explicit confirm first.
    if (live && enabled && account !== 'whatsapp') {
      const ok = await confirmAction(
        `Live ${account} test?`,
        'Posting mode is live, so this test will publish a real public '
        + `post on ${account}. Continue?`,
        'Publish test post');
      if (!ok) return;
    }
    if (live && enabled && account === 'whatsapp') {
      const ok = await confirmAction('Live WhatsApp test?',
        'Posting mode is live, so a real test message will be sent to your own phone only.',
        'Send test');
      if (!ok) return;
    }
    setTesting(account); setActionError(undefined);
    try {
      const result = await api.testChannel(
        currentProgram.slug, account, live && enabled);
      setTestResults((r) => [result, ...r]);
    } catch (e) {
      setActionError(e instanceof Error ? e.message
        : `The ${account} test did not go through.`);
    } finally { setTesting(undefined); }
  };

  // --- One-tap Meta connect. Connecting stores the account/token
  // only; enabling the account / live posting stays manual below.
  const finishSelect = async (
    session: MetaConnectSession, payload: MetaConnectSelectPayload,
  ) => {
    setMetaBusy('select'); setMetaError(undefined); setMetaNotice(undefined);
    try {
      const result = await api.metaConnectSelect(
        currentProgram.slug, session.session_id, payload);
      setPendingSession(undefined);
      setSelectedWhatsAppKey(undefined); setSelectedPageId(undefined);
      setSetupNotes(result.setup?.notes ?? []);
      setMetaNoticeTone('success');
      setMetaNotice(
        'Connected. Account stays off/preview mode until you enable it below.');
      await refreshMetaStatus();
      await reload();
    } catch (e) {
      setMetaError(e instanceof Error ? e.message
        : 'Could not finish connecting. Please try again.');
    } finally { setMetaBusy(undefined); }
  };

  /** Assets are in: auto-select a single choice, else show the
   * picker. A lone Page with a linked Instagram still goes through
   * the picker so the Instagram toggle is the organizer's call. */
  const handleMetaSession = async (session: MetaConnectSession) => {
    if (session.status === 'completed') {
      setMetaNoticeTone('success');
      setMetaNotice(
        'Connected. Account stays off/preview mode until you enable it below.');
      await refreshMetaStatus();
      await reload();
      return;
    }
    if (session.status === 'failed' || session.status === 'expired') {
      setMetaError(metaSessionError(session)
        ?? (session.status === 'expired'
          ? 'That Meta sign-in expired before it finished. Please try connecting again.'
          : 'Meta connect did not finish. Please try connecting again.'));
      return;
    }
    if (session.status === 'pending_auth') {
      setMetaError('Meta sign-in did not finish, so nothing was '
        + 'connected. Please try connecting again.');
      return;
    }
    // assets_pending
    if (session.channel === 'whatsapp') {
      const options = whatsAppOptions(session);
      if (options.length === 0) {
        setMetaError('No WhatsApp numbers came back from Meta. Check '
          + 'that the account you signed in with manages a WhatsApp '
          + 'Business account with a registered number, then try again.');
        return;
      }
      if (options.length === 1) {
        await finishSelect(session, {
          waba_id: options[0].account.waba_id,
          phone_number_id: options[0].phone.id,
        });
        return;
      }
    } else {
      const pages = session.assets?.pages ?? [];
      if (pages.length === 0) {
        setMetaError('No Facebook Pages came back from Meta. Check '
          + 'that the account you signed in with manages this '
          + "program's Page, then try again.");
        return;
      }
      if (pages.length === 1 && !pages[0].instagram) {
        await finishSelect(session, {
          page_id: pages[0].page_id, connect_instagram: false,
        });
        return;
      }
      if (pages.length === 1) setSelectedPageId(pages[0].page_id);
    }
    setPendingSession(session);
  };

  const connectMeta = async (account: MetaConnectChannel) => {
    if (Platform.OS === 'web') {
      // expo-web-browser auth sessions need the native app scheme
      // redirect; on web they cannot return to the app.
      setMetaError('One-tap Meta connect is not available in the web ' +
        'app yet. Use the mobile app, or Advanced: manual tokens below.');
      return;
    }
    setMetaBusy(account); setMetaError(undefined); setMetaNotice(undefined);
    setSetupNotes([]); setPendingSession(undefined);
    setSelectedWhatsAppKey(undefined); setSelectedPageId(undefined);
    setConnectInstagram(true);
    try {
      const start = await api.metaConnectStart(currentProgram.slug, account);
      const result = await WebBrowser.openAuthSessionAsync(
        start.authorization_url, META_CONNECT_REDIRECT);
      if (result.type !== 'success') {
        setMetaNoticeTone('info');
        setMetaNotice('Meta sign-in was cancelled. Nothing was connected.');
        return;
      }
      const redirect = parseMetaConnectRedirect(result.url);
      const sessionId = redirect.sessionId ?? start.session_id;
      // The callback may land a beat before assets are ready.
      let session = await api.metaConnectSession(
        currentProgram.slug, sessionId);
      for (let attempt = 0;
        session.status === 'pending_auth' && attempt < 3; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        session = await api.metaConnectSession(
          currentProgram.slug, sessionId);
      }
      if (redirect.status === 'error' || redirect.error) {
        setMetaError(metaSessionError(session) ?? redirect.error
          ?? 'Meta sign-in did not finish. Nothing was connected.');
        return;
      }
      await handleMetaSession(session);
    } catch (e) {
      if (e instanceof ApiError
        && e.code === 'meta_connect_not_configured') {
        setMetaError(META_NOT_CONFIGURED_NOTE);
        void refreshMetaStatus();
      } else {
        setMetaError(e instanceof Error ? e.message
          : 'Could not start Meta connect. Please try again.');
      }
    } finally { setMetaBusy(undefined); }
  };

  const confirmMetaSelection = async () => {
    if (!pendingSession) return;
    if (pendingSession.channel === 'whatsapp') {
      const option = whatsAppOptions(pendingSession)
        .find((o) => o.key === selectedWhatsAppKey);
      if (!option) return;
      await finishSelect(pendingSession, {
        waba_id: option.account.waba_id,
        phone_number_id: option.phone.id,
      });
    } else {
      const page = (pendingSession.assets?.pages ?? [])
        .find((p) => p.page_id === selectedPageId);
      if (!page) return;
      await finishSelect(pendingSession, {
        page_id: page.page_id,
        connect_instagram: Boolean(page.instagram && connectInstagram),
      });
    }
  };

  const disconnectMeta = async (
    account: MetaConnectChannel | 'instagram', label: string,
  ) => {
    const ok = await confirmAction(`Disconnect ${label}?`,
      `This removes the connected ${label} account/token for this `
      + 'program, so the account stops using it. You can reconnect '
      + 'later, or paste a manual token below.',
      'Disconnect');
    if (!ok) return;
    setMetaBusy(`disconnect-${account}`);
    setMetaError(undefined); setMetaNotice(undefined); setSetupNotes([]);
    try {
      setMetaStatus(await api.metaConnectDisconnect(
        currentProgram.slug, account));
      setMetaNoticeTone('success');
      setMetaNotice(`${label} disconnected.`);
      await reload();
    } catch (e) {
      setMetaError(e instanceof Error ? e.message
        : `Could not disconnect ${label}. Please try again.`);
    } finally { setMetaBusy(undefined); }
  };

  const metaStatusLine = (
    label: string,
    entry: {
      connected: boolean; enabled: boolean; token_configured: boolean;
      health: MetaConnectHealth | null;
    } | undefined,
    identity?: string | null,
  ) => {
    if (!entry) {
      return metaLoading ? `${label}: checking…`
        : `${label}: status unavailable`;
    }
    if (!entry.connected) {
      return `${label}: Not connected`
        + (entry.token_configured ? ' (manual token configured)' : '');
    }
    return `${label}: Connected${identity ? ` (${identity})` : ''}`
      + (entry.enabled ? ' · enabled' : ' · off');
  };
  const selectedPage = pendingSession?.channel === 'facebook'
    ? (pendingSession.assets?.pages ?? [])
      .find((p) => p.page_id === selectedPageId)
    : undefined;

  return (
    <Screen>
      <Text style={typography.title}>WhatsApp / Facebook / Instagram</Text>
      <Text style={typography.body}>
        These accounts belong to {currentProgram.brand_name ?? currentProgram.name}
        {' '}only. Tokens are stored encrypted and never shown again.
        Posting stays in preview mode until you switch it to live.
      </Text>
      <Card>
        <Text style={typography.heading}>Connect accounts</Text>
        <Text style={typography.small}>
          One-tap connect signs you in with Meta and stores the account
          for this program. Connecting does not turn anything on: the
          account stays off/preview mode until you enable it below.
        </Text>
        <Text style={typography.body}>
          {metaStatusLine('WhatsApp', metaStatus?.whatsapp,
            metaStatus?.whatsapp.display_number
            ?? (metaStatus?.whatsapp.phone_number_id_masked
              ? `number ID ${metaStatus.whatsapp.phone_number_id_masked}`
              : undefined))}
        </Text>
        {metaHealthText(metaStatus?.whatsapp.health) ? (
          <Text style={typography.small}>
            {metaHealthText(metaStatus?.whatsapp.health)}
          </Text>
        ) : null}
        <Text style={typography.body}>
          {metaStatusLine('Facebook', metaStatus?.facebook,
            metaStatus?.facebook.handle
            ?? (metaStatus?.facebook.page_id_masked
              ? `Page ID ${metaStatus.facebook.page_id_masked}`
              : undefined))}
        </Text>
        {metaHealthText(metaStatus?.facebook.health) ? (
          <Text style={typography.small}>
            {metaHealthText(metaStatus?.facebook.health)}
          </Text>
        ) : null}
        <Text style={typography.body}>
          {metaStatusLine('Instagram', metaStatus?.instagram,
            metaStatus?.instagram.handle
            ?? (metaStatus?.instagram.account_id_masked
              ? `account ID ${metaStatus.instagram.account_id_masked}`
              : undefined))}
        </Text>
        {metaHealthText(metaStatus?.instagram.health) ? (
          <Text style={typography.small}>
            {metaHealthText(metaStatus?.instagram.health)}
          </Text>
        ) : null}
        {metaStatus && !metaStatus.configured.whatsapp ? (
          <Notice message={`WhatsApp: ${META_NOT_CONFIGURED_NOTE}`} />
        ) : null}
        {metaStatus && !metaStatus.configured.facebook ? (
          <Notice message={`Facebook / Instagram: ${META_NOT_CONFIGURED_NOTE}`} />
        ) : null}
        <Button variant="secondary"
          title={metaStatus?.whatsapp.connected
            ? 'Reconnect WhatsApp' : 'Connect WhatsApp'}
          loading={metaBusy === 'whatsapp'}
          disabled={metaBusy !== undefined || metaLoading
            || metaStatus?.configured.whatsapp === false}
          onPress={() => void connectMeta('whatsapp')} />
        <Button variant="secondary"
          title={metaStatus?.facebook.connected
            ? 'Reconnect Facebook & Instagram'
            : 'Connect Facebook & Instagram'}
          loading={metaBusy === 'facebook'}
          disabled={metaBusy !== undefined || metaLoading
            || metaStatus?.configured.facebook === false}
          onPress={() => void connectMeta('facebook')} />
        {metaStatus?.whatsapp.connected ? (
          <Button title="Disconnect WhatsApp" variant="danger"
            loading={metaBusy === 'disconnect-whatsapp'}
            disabled={metaBusy !== undefined}
            onPress={() => void disconnectMeta('whatsapp', 'WhatsApp')} />
        ) : null}
        {metaStatus?.facebook.connected ? (
          <Button title="Disconnect Facebook" variant="danger"
            loading={metaBusy === 'disconnect-facebook'}
            disabled={metaBusy !== undefined}
            onPress={() => void disconnectMeta('facebook', 'Facebook')} />
        ) : null}
        {metaStatus?.instagram.connected ? (
          <Button title="Disconnect Instagram" variant="danger"
            loading={metaBusy === 'disconnect-instagram'}
            disabled={metaBusy !== undefined}
            onPress={() => void disconnectMeta('instagram', 'Instagram')} />
        ) : null}
        {pendingSession ? (
          <View style={{ gap: 8 }}>
            <Text style={typography.body}>
              {pendingSession.channel === 'whatsapp'
                ? 'Pick the WhatsApp number for this program:'
                : 'Pick the Facebook Page for this program:'}
            </Text>
            {pendingSession.channel === 'whatsapp'
              ? whatsAppOptions(pendingSession).map((option) => (
                <Chip key={option.key} label={option.label}
                  selected={option.key === selectedWhatsAppKey}
                  onPress={() => setSelectedWhatsAppKey(option.key)} />
              ))
              : (pendingSession.assets?.pages ?? []).map((page) => (
                <Chip key={page.page_id} label={pageLabel(page)}
                  selected={page.page_id === selectedPageId}
                  onPress={() => setSelectedPageId(page.page_id)} />
              ))}
            {selectedPage?.instagram ? (
              <ToggleRow
                label={`Also connect Instagram @${
                  selectedPage.instagram.username ?? 'linked account'}`}
                value={connectInstagram}
                onChange={setConnectInstagram}
                description="Uses the Instagram business account linked to this Page. Posting still stays off/preview mode until you enable it below." />
            ) : null}
            <Button variant="secondary"
              title={pendingSession.channel === 'whatsapp'
                ? 'Use selected number' : 'Use selected Page'}
              loading={metaBusy === 'select'}
              disabled={metaBusy !== undefined
                || (pendingSession.channel === 'whatsapp'
                  ? !selectedWhatsAppKey : !selectedPageId)}
              onPress={() => void confirmMetaSelection()} />
            <Button title="Cancel selection" variant="ghost"
              disabled={metaBusy !== undefined}
              onPress={() => {
                setPendingSession(undefined);
                setMetaNoticeTone('info');
                setMetaNotice(
                  'Selection cancelled. Nothing was connected yet.');
              }} />
          </View>
        ) : null}
        {setupNotes.length > 0 ? (
          <View style={{ gap: 4 }}>
            <Text style={typography.body}>Setup notes</Text>
            {setupNotes.map((note, i) => (
              <Text key={`${i}-${note}`} style={typography.small}>
                {'• '}{note}
              </Text>
            ))}
          </View>
        ) : null}
        {metaNotice ? <Notice message={metaNotice} tone={metaNoticeTone} /> : null}
        {metaError ? <Notice message={metaError} tone="error" /> : null}
        {!metaStatus && !metaLoading && metaError ? (
          <Button title="Retry connection status" variant="secondary"
            onPress={() => {
              setMetaError(undefined); void refreshMetaStatus();
            }} />
        ) : null}
      </Card>
      <Button title={showAdvanced
          ? 'Hide advanced account settings'
          : 'Advanced account settings (templates, tokens, message rules)'}
        variant="secondary" onPress={() => setShowAdvanced(v => !v)} />
      {showAdvanced ? (<>
      <Card>
        <Text style={typography.heading}>WhatsApp account</Text>
        <ToggleRow label="WhatsApp enabled for this program"
          value={Boolean(form.whatsapp_enabled)}
          onChange={(v) => set('whatsapp_enabled', v)}
          description="Signup invitations, reminders and codes send from this number." />
        <TextField label="Display number (optional)" value={text('whatsapp_display_number')}
          onChangeText={(v) => set('whatsapp_display_number', v)}
          keyboardType="phone-pad" placeholder="+1 425 555 0100" />
        <TextField label="Phone number ID (Meta, optional)" value={text('whatsapp_phone_number_id')}
          onChangeText={(v) => set('whatsapp_phone_number_id', v)} autoCapitalize="none" />
        <TextField label="WhatsApp Business account ID (optional)"
          value={text('whatsapp_business_account_id')}
          onChangeText={(v) => set('whatsapp_business_account_id', v)}
          autoCapitalize="none" />
        <TextField label="OTP template name (optional)" value={text('whatsapp_otp_template')}
          onChangeText={(v) => set('whatsapp_otp_template', v)} autoCapitalize="none"
          hint="Blank uses the deployment default template." />
        <TextField label="Signup invitation template name (optional)" value={text('whatsapp_offer_template')}
          onChangeText={(v) => set('whatsapp_offer_template', v)} autoCapitalize="none" />
        <TextField label="Invite template name (optional, signup_invite, once approved)"
          value={text('whatsapp_signup_invite_template')}
          onChangeText={(v) => set('whatsapp_signup_invite_template', v)}
          autoCapitalize="none" />
        <TextField label="Reminder (1 month) template (optional)"
          value={text('whatsapp_reminder_1month_template')}
          onChangeText={(v) => set('whatsapp_reminder_1month_template', v)}
          autoCapitalize="none" />
        <TextField label="Reminder (1 week) template (optional)"
          value={text('whatsapp_reminder_1week_template')}
          onChangeText={(v) => set('whatsapp_reminder_1week_template', v)}
          autoCapitalize="none" />
        <TextField label="Welcome / introduction template name (optional)"
          value={text('whatsapp_intro_template')}
          onChangeText={(v) => set('whatsapp_intro_template', v)}
          autoCapitalize="none"
          hint="Sent once when a volunteer is added: approved list, reply YES / MANUAL / LEAVE / STOP." />
      </Card>
      <Card>
        <Text style={typography.heading}>Welcome message groups</Text>
        <TextField required label="Welcome message group size"
          value={text('whatsapp_trial_batch_size')}
          onChangeText={(v) => set('whatsapp_trial_batch_size', v)}
          keyboardType="number-pad"
          hint="Welcomes for an uploaded list send in batches of this size (default 10), pausing for your review between batches. The next batch never auto-sends." />
        <TextField required label="Opt-out warning threshold (% of sent)"
          value={text('whatsapp_trial_opt_out_threshold_percent')}
          onChangeText={(v) => set(
            'whatsapp_trial_opt_out_threshold_percent', v)}
          keyboardType="number-pad"
          hint="Additional per-chunk trigger: warn when a chunk's program opt-out/STOP rate is above this share of sent (default 25%). Clean the list, or the WhatsApp account might get blocked. Continuing past a warning needs explicit confirmation, re-acknowledged on every Continue." />
        {gateFields.map(([key, label, hint]) => (
          <TextField required key={key} label={label} value={text(key)}
            onChangeText={(v) => set(key, v)}
            keyboardType="number-pad" hint={hint} />
        ))}
        <Text style={typography.small}>
          Gate settings are snapshotted onto each batch when it is
          created, so changes here apply to new batches only, never
          retroactively to one already sending.
        </Text>
      </Card>
      <Card>
        <Text style={typography.heading}>Facebook / Instagram</Text>
        <ToggleRow label="Facebook posting enabled"
          value={Boolean(form.facebook_enabled)}
          onChange={(v) => set('facebook_enabled', v)} />
        <TextField label="Facebook Page ID (optional)" value={text('facebook_page_id')}
          onChangeText={(v) => set('facebook_page_id', v)} autoCapitalize="none" />
        <TextField label="Facebook handle (optional)" value={text('facebook_handle')}
          onChangeText={(v) => set('facebook_handle', v)} autoCapitalize="none"
          placeholder="@SewaSeattle" />
        <ToggleRow label="Instagram posting enabled"
          value={Boolean(form.instagram_enabled)}
          onChange={(v) => set('instagram_enabled', v)} />
        <TextField label="Instagram business account ID (optional)"
          value={text('instagram_business_account_id')}
          onChangeText={(v) => set('instagram_business_account_id', v)}
          autoCapitalize="none" />
        <TextField label="Instagram handle (optional)" value={text('instagram_handle')}
          onChangeText={(v) => set('instagram_handle', v)} autoCapitalize="none"
          placeholder="@sewa.seattle" />
        <ToggleRow label="Live posting (off = preview mode, log only)"
          value={form.posting_mode === 'live'}
          onChange={(v) => set('posting_mode', v ? 'live' : 'dry_run')}
          description="Thank-you posts publish only when this is on and the account is enabled." />
      </Card>
      <Card>
        <Text style={typography.heading}>
          Advanced: manual tokens (fallback)
        </Text>
        <Text style={typography.small}>
          Only needed if one-tap connect above is unavailable, or you
          manage Meta tokens yourself. Tokens are write-only: leave a
          field blank to keep the stored value. Saving a manual token
          does not enable the account either.
        </Text>
        {SECRET_FIELDS.map(([key, label]) => (
          <TextField key={key} label={`${label} (optional)`} value={secrets[key] ?? ''}
            onChangeText={(v) => setSecrets(s => ({ ...s, [key]: v }))}
            autoCapitalize="none" secureTextEntry hint={secretStatus(key)} />
        ))}
      </Card>
      </>) : null}
      <Card>
        <Text style={typography.heading}>Test accounts</Text>
        <Text style={typography.small}>
          Mode: {String(form.posting_mode ?? data?.posting_mode ?? 'dry_run') === 'live'
            ? 'live (real sends/posts, with confirmation)'
            : 'preview mode (nothing sent or posted)'}.
          WhatsApp tests go to your own phone only. Save first
          if you changed the mode or toggles.
        </Text>
        <Button title="Test WhatsApp" variant="secondary"
          loading={testing === 'whatsapp'}
          onPress={() => void runTest('whatsapp')} />
        <Button title="Test Facebook" variant="secondary"
          loading={testing === 'facebook'}
          onPress={() => void runTest('facebook')} />
        <Button title="Test Instagram" variant="secondary"
          loading={testing === 'instagram'}
          onPress={() => void runTest('instagram')} />
        {testResults.map((r, i) => (
          <View key={`${r.channel}-${i}`}>
            <Text style={typography.body}>
              {r.channel}: {r.status} ({r.mode})
            </Text>
            <Text style={typography.small}>{r.detail}</Text>
            {r.to ? <Text style={typography.small}>To: {r.to}</Text> : null}
            {r.external_id
              ? <Text style={typography.small}>Post ID: {r.external_id}</Text> : null}
            {r.error ? <Text style={typography.small}>{r.error}</Text> : null}
          </View>
        ))}
      </Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      <Button title="Save" onPress={save} loading={busy} />
    </Screen>
  );
}
