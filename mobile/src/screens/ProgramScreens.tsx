import React, { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { ChannelConfig, ChannelTestResult } from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, Screen, TextField, ToggleRow,
} from '../components/ui';
import { roleSummary, rolesOf, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Current program + role(s), with a persisted switcher. Shown on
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

/** Supervisor: edit program name/branding/city shown on signup links. */
export function ProgramSettingsScreen() {
  const { currentProgram, refreshPrograms } = useAuth();
  const [form, setForm] = useState({ name: '', brand_name: '', tagline: '',
    city: '', region: '', description: '', logo_url: '' });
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
    }
  }, [currentProgram]);

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Join a program first, then its settings appear here." /></Screen>;
  }
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = async () => {
    setBusy(true); setNotice(undefined); setError(undefined);
    try {
      await api.updateProgram(currentProgram.slug, form);
      await refreshPrograms();
      setNotice('Program settings saved. Signup links now show the update.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save program settings.');
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Program settings</Text>
      <Text style={typography.small}>
        Signup link for this program: {currentProgram.signup_url
          ?? `/signup/${currentProgram.slug}`}
      </Text>
      <TextField label="Program name" value={form.name}
        onChangeText={(v) => set({ name: v })} />
      <TextField label="Brand name (shown to volunteers)" value={form.brand_name}
        onChangeText={(v) => set({ brand_name: v })} />
      <TextField label="Tagline" value={form.tagline}
        onChangeText={(v) => set({ tagline: v })} />
      <TextField label="City" value={form.city}
        onChangeText={(v) => set({ city: v })} />
      <TextField label="Region" value={form.region}
        onChangeText={(v) => set({ region: v })} />
      <TextField label="Description" value={form.description} multiline
        onChangeText={(v) => set({ description: v })} />
      <TextField label="Logo URL (optional)" value={form.logo_url}
        onChangeText={(v) => set({ logo_url: v })} autoCapitalize="none" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Save program settings" onPress={save} loading={busy} />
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

/**
 * Supervisor: this program's own WhatsApp account and Facebook /
 * Instagram handles. Secrets are write-only — the server returns only
 * configured status + masked last 4, and blank means "leave unchanged".
 */
export function ChannelSettingsScreen() {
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

  useEffect(() => {
    if (data) {
      const next: Record<string, string | boolean> = {};
      for (const [key, value] of Object.entries(data)) {
        if (typeof value === 'string' || typeof value === 'boolean') next[key] = value;
        // Numeric guardrail settings (trial batch size, thresholds,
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
      message="Channel settings belong to a program." /></Screen>;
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
          throw new Error('Trial batch size must be at least 1.');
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
      setNotice('Channel settings saved for this program.');
      await reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message
        : 'Could not save channel settings.');
    } finally { setBusy(false); }
  };
  const runTest = async (channel: 'whatsapp' | 'facebook' | 'instagram') => {
    const live = (data?.posting_mode ?? form.posting_mode) === 'live';
    const enabled = channel === 'whatsapp' ? Boolean(form.whatsapp_enabled)
      : channel === 'facebook' ? Boolean(form.facebook_enabled)
        : Boolean(form.instagram_enabled);
    // A live social test publishes a public post: explicit confirm first.
    if (live && enabled && channel !== 'whatsapp') {
      const ok = await confirmAction(
        `Live ${channel} test?`,
        'Posting mode is live, so this test will publish a real public '
        + `post on ${channel}. Continue?`,
        'Publish test post');
      if (!ok) return;
    }
    if (live && enabled && channel === 'whatsapp') {
      const ok = await confirmAction('Live WhatsApp test?',
        'Posting mode is live, so a real test message will be sent to your own phone only.',
        'Send test');
      if (!ok) return;
    }
    setTesting(channel); setActionError(undefined);
    try {
      const result = await api.testChannel(
        currentProgram.slug, channel, live && enabled);
      setTestResults((r) => [result, ...r]);
    } catch (e) {
      setActionError(e instanceof Error ? e.message
        : `The ${channel} test did not go through.`);
    } finally { setTesting(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>WhatsApp / Facebook / Instagram</Text>
      <Text style={typography.body}>
        These accounts belong to {currentProgram.brand_name ?? currentProgram.name}
        {' '}only. Tokens are stored encrypted and never shown again.
        Posting stays in dry-run until you switch it to live.
      </Text>
      <Card>
        <Text style={typography.heading}>WhatsApp account</Text>
        <ToggleRow label="WhatsApp enabled for this program"
          value={Boolean(form.whatsapp_enabled)}
          onChange={(v) => set('whatsapp_enabled', v)}
          description="Offers, reminders and codes send from this number." />
        <TextField label="Display number" value={text('whatsapp_display_number')}
          onChangeText={(v) => set('whatsapp_display_number', v)}
          keyboardType="phone-pad" placeholder="+1 425 555 0100" />
        <TextField label="Phone number ID (Meta)" value={text('whatsapp_phone_number_id')}
          onChangeText={(v) => set('whatsapp_phone_number_id', v)} autoCapitalize="none" />
        <TextField label="WhatsApp Business account ID"
          value={text('whatsapp_business_account_id')}
          onChangeText={(v) => set('whatsapp_business_account_id', v)}
          autoCapitalize="none" />
        <TextField label="OTP template name" value={text('whatsapp_otp_template')}
          onChangeText={(v) => set('whatsapp_otp_template', v)} autoCapitalize="none"
          hint="Blank uses the deployment default template." />
        <TextField label="Shift offer template name" value={text('whatsapp_offer_template')}
          onChangeText={(v) => set('whatsapp_offer_template', v)} autoCapitalize="none" />
        <TextField label="Reminder (1 month) template"
          value={text('whatsapp_reminder_1month_template')}
          onChangeText={(v) => set('whatsapp_reminder_1month_template', v)}
          autoCapitalize="none" />
        <TextField label="Reminder (1 week) template"
          value={text('whatsapp_reminder_1week_template')}
          onChangeText={(v) => set('whatsapp_reminder_1week_template', v)}
          autoCapitalize="none" />
        <TextField label="Welcome / introduction template name"
          value={text('whatsapp_intro_template')}
          onChangeText={(v) => set('whatsapp_intro_template', v)}
          autoCapitalize="none"
          hint="Sent once when a volunteer is added: approved list, reply YES / MANUAL / LEAVE / STOP." />
      </Card>
      <Card>
        <Text style={typography.heading}>WhatsApp opt-in guardrails</Text>
        <ToggleRow
          label="Require volunteer-confirmed opt-in"
          value={form.whatsapp_opt_in_strictness === 'confirmation_required'}
          onChange={(v) => set('whatsapp_opt_in_strictness',
            v ? 'confirmation_required' : 'attestation_allowed')}
          description="Off (default): a supervisor attestation that an existing volunteer agreed to WhatsApp coordination is enough for shift messages. On: only volunteers who confirmed themselves receive business-initiated shift messages; attested and unknown are blocked. Opted-out is always blocked." />
        <TextField label="Welcome trial batch size"
          value={text('whatsapp_trial_batch_size')}
          onChangeText={(v) => set('whatsapp_trial_batch_size', v)}
          keyboardType="number-pad"
          hint="Welcomes for an uploaded list send in batches of this size (default 10), pausing for your review between batches. The next batch never auto-sends." />
        <TextField label="Opt-out warning threshold (% of sent)"
          value={text('whatsapp_trial_opt_out_threshold_percent')}
          onChangeText={(v) => set(
            'whatsapp_trial_opt_out_threshold_percent', v)}
          keyboardType="number-pad"
          hint="Additional per-chunk trigger: warn when a chunk's program opt-out/STOP rate is above this share of sent (default 25%). Clean the list, or the WhatsApp account might get blocked. Continuing past a warning needs explicit confirmation, re-acknowledged on every Continue." />
        {gateFields.map(([key, label, hint]) => (
          <TextField key={key} label={label} value={text(key)}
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
        <TextField label="Facebook Page ID" value={text('facebook_page_id')}
          onChangeText={(v) => set('facebook_page_id', v)} autoCapitalize="none" />
        <TextField label="Facebook handle" value={text('facebook_handle')}
          onChangeText={(v) => set('facebook_handle', v)} autoCapitalize="none"
          placeholder="@SewaSeattle" />
        <ToggleRow label="Instagram posting enabled"
          value={Boolean(form.instagram_enabled)}
          onChange={(v) => set('instagram_enabled', v)} />
        <TextField label="Instagram business account ID"
          value={text('instagram_business_account_id')}
          onChangeText={(v) => set('instagram_business_account_id', v)}
          autoCapitalize="none" />
        <TextField label="Instagram handle" value={text('instagram_handle')}
          onChangeText={(v) => set('instagram_handle', v)} autoCapitalize="none"
          placeholder="@sewa.seattle" />
        <ToggleRow label="Live posting (off = dry-run, log only)"
          value={form.posting_mode === 'live'}
          onChange={(v) => set('posting_mode', v ? 'live' : 'dry_run')}
          description="Recognition posts publish only when this is on and the channel is enabled." />
      </Card>
      <Card>
        <Text style={typography.heading}>Secret tokens (write-only)</Text>
        {SECRET_FIELDS.map(([key, label]) => (
          <TextField key={key} label={label} value={secrets[key] ?? ''}
            onChangeText={(v) => setSecrets((s) => ({ ...s, [key]: v }))}
            autoCapitalize="none" secureTextEntry hint={secretStatus(key)} />
        ))}
      </Card>
      <Card>
        <Text style={typography.heading}>Test channels</Text>
        <Text style={typography.small}>
          Mode: {String(form.posting_mode ?? data?.posting_mode ?? 'dry_run') === 'live'
            ? 'live (real sends/posts, with confirmation)'
            : 'dry-run (simulated, nothing sent or posted)'}.
          WhatsApp tests go to your own phone only. Save settings first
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
      <Button title="Save channel settings" onPress={save} loading={busy} />
    </Screen>
  );
}
