import React, { useState } from 'react';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { MainStackParamList } from '../navigation/types';
import { Share, Text, View } from 'react-native';
import { api, IS_SIMULATION_ENV } from '../api/client';
import type {
  Id, SimulationKind, SimulationLink, SimulationLinkCreate,
} from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, Notice, Screen,
  TextField,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { formatDate } from '../utils/format';

const KINDS: { kind: SimulationKind; label: string; help: string }[] = [
  { kind: 'offer', label: 'Offer', help: 'Accept / decline, then choose an alternate Sunday. Pick the Sunday and the family who was offered it (or paste an offer ID).' },
  { kind: 'reminder', label: 'Reminder', help: 'Confirm coming, or ask for a substitute. Pick the Sunday and the confirmed family (or paste an offer ID).' },
  { kind: 'replacement', label: 'Replacement', help: 'Cover / decline a substitute ask. Pick the open replacement and the family being asked to cover.' },
  { kind: 'welcome', label: 'Welcome', help: 'YES / MANUAL / LEAVE / STOP / START replies for a volunteer family.' },
  { kind: 'family_invite', label: 'Family invite', help: 'The invited member confirms their number. Paste the member ID (from the family record).' },
  { kind: 'party_decision', label: 'Party decision', help: 'Host accepts/declines join requests, or a guest family views its decision. Pick the party; leave family empty for the host view.' },
  { kind: 'upload_pics', label: 'Upload pics', help: 'Upload a picture with consent. Pick the party (or a Sunday) and optionally the family.' },
  { kind: 'otp', label: 'Sign-in code', help: 'Request and verify a sign-in code. The staging code is shown on the simulation page only.' },
];

function Picker({ label, options, selected, onSelect }: {
  label: string;
  options: { id: Id; label: string }[];
  selected?: string;
  onSelect: (id: string | undefined) => void;
}) {
  if (!options.length) return null;
  return (
    <View>
      <Text style={typography.small}>{label}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {options.slice(0, 24).map((o) => (
          <Chip key={String(o.id)} label={o.label}
            selected={selected === String(o.id)}
            onPress={() => onSelect(
              selected === String(o.id) ? undefined : String(o.id))} />
        ))}
      </View>
    </View>
  );
}

const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/**
 * Organizer: mint staging WhatsApp simulation links. While Meta
 * templates are in review, each link stands in for one WhatsApp
 * message/reply on a clearly labelled simulation page. Entry is
 * hidden in production builds and the backend refuses there too.
 */
export function SimulationLinksScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<MainStackParamList>>();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const [kind, setKind] = useState<SimulationKind>('offer');
  const [familyId, setFamilyId] = useState<string | undefined>();
  const [shiftId, setShiftId] = useState<string | undefined>();
  const [replacementId, setReplacementId] = useState<string | undefined>();
  const [partyId, setPartyId] = useState<string | undefined>();
  const [offerId, setOfferId] = useState('');
  const [memberId, setMemberId] = useState('');
  const [joinRequestId, setJoinRequestId] = useState('');
  const [expiresHours, setExpiresHours] = useState('72');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [created, setCreated] = useState<SimulationLink | undefined>();

  const context = useAsync(async () => {
    if (!slug) return undefined;
    const [members, shifts, replacements, parties] = await Promise.allSettled([
      api.programMembers(slug), api.shifts(slug),
      api.replacements(slug, 'open'), api.parties(slug),
    ]);
    const value = <T,>(r: PromiseSettledResult<T[]>) =>
      (r.status === 'fulfilled' ? r.value : []);
    return {
      members: value(members), shifts: value(shifts),
      replacements: value(replacements), parties: value(parties),
    };
  }, [slug]);
  const links = useAsync(
    () => (slug ? api.simulationLinks(slug) : Promise.resolve([])), [slug]);

  if (!IS_SIMULATION_ENV) {
    return (
      <Screen>
        <EmptyState title="Simulation links are staging-only"
          message="They stand in for WhatsApp while templates are in review and are disabled in production. Next: back to Manage."
          actionTitle="Back to Manage"
          onAction={() => navigation.navigate('Tabs', { screen: 'Manage' })} />
      </Screen>
    );
  }
  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Choose where you serve first."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }

  const familyOptions = (context.data?.members ?? []).flatMap((m) => {
    const id = m.family_id ?? m.family?.id;
    const name = m.family_name ?? m.family?.name;
    return id && name ? [{ id, label: name }] : [];
  });
  const shiftOptions = (context.data?.shifts ?? []).map((s) => ({
    id: s.id,
    label: `${formatDate(s.date)} · ${s.shelter?.name ?? s.shelter_name ?? 'Sunday'}`
      + (s.cook_family ? ` · ${s.cook_family.name}` : ''),
  }));
  const replacementOptions = (context.data?.replacements ?? []).map((r) => ({
    id: r.id,
    label: `${formatDate(r.shift_date)} · ${r.shelter?.name ?? 'Sunday'}`
      + (r.requested_by_family ? ` · ${r.requested_by_family.name} needs cover` : ''),
  }));
  const partyOptions = (context.data?.parties ?? []).map((p) => ({
    id: p.id,
    label: `${formatDate(p.date)} · ${p.title}`
      + (p.host_family ? ` · ${p.host_family.name}` : ''),
  }));

  const generate = async () => {
    const body: SimulationLinkCreate = { kind, program_slug: slug };
    const hours = Number(expiresHours);
    if (Number.isFinite(hours) && hours > 0) body.expires_in_hours = hours;
    if (kind === 'offer' || kind === 'reminder') {
      if (offerId.trim()) body.offer_id = offerId.trim();
      else { body.shift_id = shiftId; body.family_id = familyId; }
    } else if (kind === 'replacement') {
      body.replacement_id = replacementId; body.family_id = familyId;
    } else if (kind === 'welcome' || kind === 'otp') {
      body.family_id = familyId;
      if (memberId.trim()) body.member_id = memberId.trim();
    } else if (kind === 'family_invite') {
      body.member_id = memberId.trim() || undefined;
    } else if (kind === 'party_decision') {
      body.party_id = partyId; body.family_id = familyId;
      if (joinRequestId.trim()) body.join_request_id = joinRequestId.trim();
    } else if (kind === 'upload_pics') {
      if (partyId) body.party_id = partyId; else body.shift_id = shiftId;
      body.family_id = familyId;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const link = await api.createSimulationLink(body);
      setCreated(link);
      setNotice('Simulation link created. Copy it now — the URL is shown only once.');
      links.reload();
    } catch (e) {
      setError(errText(e, 'Could not create the simulation link.'));
    } finally { setBusy(false); }
  };

  const copyOrShare = async (url: string) => {
    const nav = (globalThis as {
      navigator?: { clipboard?: { writeText: (t: string) => Promise<void> } };
    }).navigator;
    try {
      if (nav?.clipboard?.writeText) {
        await nav.clipboard.writeText(url);
        setNotice('Simulation link copied.');
        return;
      }
    } catch { /* fall through to share sheet */ }
    await Share.share({ message: `Staging simulation link: ${url}` });
  };

  const revoke = async (link: SimulationLink) => {
    setError(undefined);
    try {
      await api.revokeSimulationLink(link.id);
      if (created?.id === link.id) setCreated(undefined);
      setNotice('Simulation link revoked.');
      links.reload();
    } catch (e) {
      setError(errText(e, 'Could not revoke that link.'));
    }
  };

  const active = KINDS.find((k) => k.kind === kind);
  return (
    <Screen>
      <Text style={typography.title}>WhatsApp simulation links</Text>
      <Text style={typography.body}>
        Staging only. Each link stands in for one WhatsApp message and reply
        while templates are in review — the page is clearly labelled a
        simulation and changes staging data only. Links expire and can be
        revoked below.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Card>
        <Text style={typography.heading}>1. What are we simulating?</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {KINDS.map((k) => (
            <Chip key={k.kind} label={k.label} selected={kind === k.kind}
              onPress={() => setKind(k.kind)} />
          ))}
        </View>
        {active ? <Text style={typography.small}>{active.help}</Text> : null}
        {context.loading ? <Loading /> : null}

        {(kind === 'offer' || kind === 'reminder' || kind === 'upload_pics') ? (
          <Picker label="Sunday" options={shiftOptions} selected={shiftId}
            onSelect={setShiftId} />
        ) : null}
        {kind === 'replacement' ? (
          <Picker label="Open replacement" options={replacementOptions}
            selected={replacementId} onSelect={setReplacementId} />
        ) : null}
        {(kind === 'party_decision' || kind === 'upload_pics') ? (
          <Picker label="Cooking party" options={partyOptions}
            selected={partyId} onSelect={setPartyId} />
        ) : null}
        {kind !== 'family_invite' ? (
          <Picker label={kind === 'party_decision'
            ? 'Family (leave empty for host view)' : 'Family'}
            options={familyOptions} selected={familyId}
            onSelect={setFamilyId} />
        ) : null}

        {(kind === 'offer' || kind === 'reminder') ? (
          <TextField label="Offer ID (optional, instead of Sunday + family)"
            value={offerId} onChangeText={setOfferId} autoCapitalize="none" />
        ) : null}
        {(kind === 'family_invite' || kind === 'welcome' || kind === 'otp') ? (
          <TextField label={kind === 'family_invite'
            ? 'Member ID (required)' : 'Member ID (optional)'}
            value={memberId} onChangeText={setMemberId} autoCapitalize="none" />
        ) : null}
        {kind === 'party_decision' ? (
          <TextField label="Join request ID (optional)"
            value={joinRequestId} onChangeText={setJoinRequestId}
            autoCapitalize="none" />
        ) : null}
        <TextField label="Expires in (hours)" value={expiresHours}
          onChangeText={setExpiresHours} keyboardType="numeric"
          hint="Default 72 hours, maximum 14 days." />
        <Button title="Generate simulation link" onPress={generate}
          loading={busy} />
      </Card>

      {created?.url ? (
        <Card>
          <Text style={typography.heading}>2. Copy / share the link</Text>
          <Text style={typography.small}>
            {created.kind_label ?? created.kind}
            {created.family_name ? ` · ${created.family_name}` : ''}
            {created.expires_at
              ? ` · expires ${formatDate(created.expires_at)}` : ''}
          </Text>
          <Text selectable style={typography.body}>{created.url}</Text>
          <Button title="Copy / share link" variant="secondary"
            onPress={() => void copyOrShare(created.url as string)} />
        </Card>
      ) : null}

      <Text style={typography.heading}>Recent simulation links</Text>
      {links.loading ? <Loading />
        : links.error
          ? <ErrorState message={links.error} onRetry={links.reload} />
          : !(links.data ?? []).length
            ? <EmptyState title="No simulation links yet"
                message="Next: create a link above. Generated links appear here so you can revoke them." />
            : (links.data ?? []).map((link) => (
              <Card key={String(link.id)}>
                <Text style={typography.body}>
                  {link.kind_label ?? link.kind}
                  {link.family_name ? ` · ${link.family_name}` : ''}
                </Text>
                <Text style={typography.small}>
                  {link.revoked_at ? 'Revoked'
                    : link.expires_at
                      ? `Expires ${formatDate(link.expires_at)}` : ''}
                  {link.last_result ? `\nLast result: ${link.last_result}` : ''}
                </Text>
                {!link.revoked_at ? (
                  <Button title="Revoke link" variant="ghost"
                    onPress={() => void revoke(link)} />
                ) : null}
              </Card>
            ))}
    </Screen>
  );
}
