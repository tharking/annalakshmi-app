import React, { useEffect, useState } from 'react';
import { Text } from 'react-native';
import { api } from '../api/client';
import type { Id, Shift } from '../api/types';
import { Button, Card, Chip, Notice, TextField, TextLink } from './ui';
import { typography } from '../theme';

/** Team invites (Kamal, Jan 1 2027): host/organizer invite named
 * families as contributor or delivery, respecting the host plan
 * open toggles and contributor cap. Pending count only here;
 * declines and invite history stay organizer-only. Nobody is
 * added until the invited family accepts. */
export function TeamInviteCard({ s, onChanged }: {
  s: Shift; onChanged: () => void;
}) {
  const id = s.primary_shift_id ?? s.id;
  const [role, setRole] = useState<'contributor' | 'delivery'>(
    'contributor');
  const [q, setQ] = useState('');
  const [found, setFound] = useState<{ id: Id; name: string }[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [pending, setPending] = useState<number | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const plan = s.host_plan;
  useEffect(() => {
    void api.teamInvites(id)
      .then((r) => setPending(r.pending_invite_count))
      .catch(() => setPending(undefined));
  }, [String(id)]);
  const toggle = (fid: string) => setPicked((cur) =>
    cur.includes(fid) ? cur.filter((x) => x !== fid) : [...cur, fid]);
  const invite = async () => {
    setBusy(true); setNotice(undefined);
    try {
      const r = await api.inviteTeam(id, picked, role);
      setPending(r.pending_invite_count);
      setNotice(r.created_count
        ? `Invited ${r.created_count} ${r.created_count === 1
          ? 'family' : 'families'} as ${role}. They join only `
          + 'if they accept.'
        : 'No new invites sent. Those families may already be '
          + 'invited, on the team, or not eligible.');
      setPicked([]);
      onChanged();
    } catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'Invites could not be sent.');
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Invite to your team</Text>
      <Text style={typography.small}>
        Invite named families as contributors or delivery.
        {pending !== undefined
          ? ` ${pending} invite${pending === 1 ? '' : 's'} pending.`
          : ''}
        {' '}You see the pending count only, never who declined.
      </Text>
      {plan ? (
        <Text style={typography.small}>
          Contributor joins {plan.contributors_open
            ? 'open' : 'closed'}
          {plan.contributor_cap !== null
            && plan.contributor_cap !== undefined
            ? `, cap ${plan.contributor_cap} `
              + `(${plan.contributor_count} joined)` : ''}
          {'. Delivery '}
          {plan.delivery_open && plan.delivery_help_needed
            ? 'open' : 'closed'}
          {'. Change cap or close joins in Host plan on the '
            + 'Signup workspace.'}
        </Text>
      ) : null}
      <Chip selected={role === 'contributor'}
        label="Invite as contributor"
        onPress={() => setRole('contributor')} />
      <Chip selected={role === 'delivery'}
        label="Invite for delivery"
        onPress={() => setRole('delivery')} />
      <TextField label="Search families by name" value={q}
        onChangeText={setQ} placeholder="e.g. Sharma" />
      <TextLink title="Search" onPress={() => {
        void api.searchFamilies(q).then(setFound)
          .catch(() => setFound([]));
      }} />
      {found.map((f) => (
        <Chip key={String(f.id)}
          selected={picked.includes(String(f.id))}
          label={`${picked.includes(String(f.id)) ? '✓ ' : ''}${f.name}`}
          onPress={() => toggle(String(f.id))} />
      ))}
      {notice ? <Notice message={notice} /> : null}
      <Button
        title={picked.length
          ? `Invite ${picked.length} selected as ${role}`
          : 'Pick families to invite'}
        loading={busy}
        onPress={() => { if (picked.length) void invite(); }} />
    </Card>
  );
}
