import React, { useEffect, useState } from 'react';
import { Image, Text, View } from 'react-native';
import { api } from '../api/client';
import type { Shift } from '../api/types';
import { Button, Card, Chip, Notice, TextField } from './ui';
import { typography } from '../theme';

type Preview = {
  caption: string; can_flag_pic: boolean; note: string;
  photos: { id: string; url?: string | null;
    flagged_for_removal?: boolean }[];
};
type Requests = {
  can_request: boolean; can_decide: boolean;
  change_requests: { id: string; kind: string; status: string;
    detail: string; applied: boolean;
    target_family?: string | null }[];
  decided?: { next_step?: string };
};
const KINDS = [
  ['date', 'Change date'], ['meals', 'Change meals'],
  ['cancel', 'Cancel Signup'],
  ['remove_contributor', 'Remove a contributor'],
  ['shelters', 'Change shelters'],
] as const;

/** Wrap up (Kamal, Jan 1 2027): thank-you preview + flag a pic
 * (organizer still posts), and host change requests that an
 * organizer decides. Removing a contributor is a request,
 * never a direct host removal. */
export function WrapUpCard({ s, onChanged }: {
  s: Shift; onChanged: () => void;
}) {
  const id = s.primary_shift_id ?? s.id;
  const [preview, setPreview] = useState<Preview | undefined>();
  const [requests, setRequests] = useState<Requests | undefined>();
  const [kind, setKind] = useState<string>('meals');
  const [detail, setDetail] = useState('');
  const [proposed, setProposed] = useState('');
  const [target, setTarget] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const load = () => {
    void api.thankYouPreview(id).then(setPreview)
      .catch(() => setPreview(undefined));
    void api.changeRequests(id).then(setRequests)
      .catch(() => setRequests(undefined));
  };
  useEffect(load, [String(id)]);
  if (!preview && !requests) return null;
  const contributors = Array.from(new Map(
    (s.contributors ?? [])
      .filter((c) => c.family_id && c.role === 'contributor')
      .map((c) => [String(c.family_id), c])).values());
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setNotice(undefined);
    try {
      await fn();
      setNotice(ok);
      load();
      onChanged();
    } catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'That did not go through.');
    } finally { setBusy(false); }
  };
  const submit = () => void act(async () => {
    const body: Record<string, unknown> = { kind, detail };
    if (kind === 'date') body.proposed_date = proposed.trim();
    if (kind === 'meals') body.proposed_meals = Number(proposed);
    if (kind === 'remove_contributor') {
      body.target_family_id = target;
    }
    setRequests(await api.createChangeRequest(id, body));
  }, 'Request sent to the organizers. They decide; nothing '
    + 'changes until they approve.');
  return (
    <Card>
      <Text style={typography.heading}>Wrap up</Text>
      {preview ? (
        <>
          <Text style={typography.small}>
            Thank-you preview. {preview.note}
          </Text>
          {preview.caption ? (
            <Text style={typography.body}>{preview.caption}</Text>
          ) : null}
          <View style={{ flexDirection: 'row', flexWrap: 'wrap',
            gap: 8 }}>
            {preview.photos.map((p) => (
              <View key={p.id} style={{ gap: 4 }}>
                {p.url ? (
                  <Image source={{ uri: p.url }}
                    style={{ width: 76, height: 76,
                      borderRadius: 12 }}
                    accessibilityLabel="Thank-you pic" />
                ) : null}
                {p.flagged_for_removal ? (
                  <Text style={typography.small}>
                    Flagged for organizer review
                  </Text>
                ) : preview.can_flag_pic ? (
                  <Chip label="Flag this pic"
                    onPress={() => void act(async () => {
                      setPreview(await api.flagThankYouPic(
                        id, p.id));
                    }, 'Pic flagged. An organizer will decide.')} />
                ) : null}
              </View>
            ))}
          </View>
        </>
      ) : null}
      {requests?.can_request ? (
        <>
          <Text style={typography.heading}>
            Request an organizer change
          </Text>
          <Text style={typography.small}>
            Date, meals, cancel, removing a contributor and
            shelters are organizer decisions. Ask here instead
            of hunting on WhatsApp.
          </Text>
          {KINDS.map(([key, label]) => (
            <Chip key={key} selected={kind === key} label={label}
              onPress={() => setKind(key)} />
          ))}
          {kind === 'date' ? (
            <TextField label="Proposed date (YYYY-MM-DD)"
              value={proposed} onChangeText={setProposed} />
          ) : null}
          {kind === 'meals' ? (
            <TextField label="Proposed meals" value={proposed}
              onChangeText={setProposed} />
          ) : null}
          {kind === 'remove_contributor'
            ? contributors.map((c) => (
              <Chip key={String(c.family_id)}
                selected={target === String(c.family_id)}
                label={c.family_name ?? c.name}
                onPress={() => setTarget(String(c.family_id))} />
            )) : null}
          <TextField label="Reason (optional)" value={detail}
            onChangeText={setDetail} />
          <Button title="Send request to organizers"
            loading={busy} onPress={submit} />
        </>
      ) : null}
      {(requests?.change_requests ?? []).map((r) => (
        <View key={r.id} style={{ gap: 4 }}>
          <Text style={typography.small}>
            {r.kind.replace(/_/g, ' ')}: {r.status}
            {r.applied ? ' (applied)' : ''}
            {r.target_family ? ` - ${r.target_family}` : ''}
            {r.detail ? ` - ${r.detail}` : ''}
          </Text>
          {requests?.can_decide && r.status === 'pending' ? (
            <>
              <Chip label="Approve" onPress={() => void act(
                async () => {
                  const out = await api.decideChangeRequest(
                    id, r.id, 'approve');
                  setRequests(out);
                  if (out.decided?.next_step) {
                    setNotice(out.decided.next_step);
                  }
                }, 'Approved.')} />
              <Chip label="Decline" onPress={() => void act(
                async () => {
                  setRequests(await api.decideChangeRequest(
                    id, r.id, 'decline'));
                }, 'Declined.')} />
            </>
          ) : null}
        </View>
      ))}
      {notice ? <Notice message={notice} /> : null}
    </Card>
  );
}
