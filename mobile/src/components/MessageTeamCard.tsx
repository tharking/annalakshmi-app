import React, { useEffect, useState } from 'react';
import { Text } from 'react-native';
import { api } from '../api/client';
import type { Shift } from '../api/types';
import { Button, Card, Chip, Notice } from './ui';
import { typography } from '../theme';

type Activity = {
  activity: { id: string; kind: string; summary: string;
    actor_family?: string | null; created_at: string }[];
  message_presets: { key: string; label: string; text: string }[];
  messages_remaining_today: number;
  can_message_team: boolean;
};

/** Message team + activity (Kamal, Jan 1 2027): preset updates
 * only, inbox and push, rate-limited. Activity log is team and
 * organizers only. */
export function MessageTeamCard({ s }: { s: Shift }) {
  const id = s.primary_shift_id ?? s.id;
  const [data, setData] = useState<Activity | undefined>();
  const [preset, setPreset] = useState('menu_ready');
  const [notice, setNotice] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const load = () => {
    void api.shiftActivity(id).then(setData)
      .catch(() => setData(undefined));
  };
  useEffect(load, [String(id)]);
  if (!data) return null;
  const send = async () => {
    setBusy(true); setNotice(undefined);
    try {
      const r = await api.messageTeam(id, preset);
      setData(r);
      setNotice('Message sent to your team.');
    } catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'Message could not be sent.');
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Message team</Text>
      {data.can_message_team ? (
        <>
          <Text style={typography.small}>
            Preset updates to your team, in the app and by push.
            {' '}{data.messages_remaining_today} left today.
          </Text>
          {data.message_presets.map((p) => (
            <Chip key={p.key} selected={preset === p.key}
              label={p.text} onPress={() => setPreset(p.key)} />
          ))}
          {notice ? <Notice message={notice} /> : null}
          <Button title="Send to team" loading={busy}
            onPress={() => void send()} />
        </>
      ) : (
        <Text style={typography.small}>
          The host can send preset updates to the team here.
        </Text>
      )}
      <Text style={typography.heading}>Activity</Text>
      {data.activity.length ? data.activity.map((a) => (
        <Text key={a.id} style={typography.small}>
          {a.summary}
          {a.actor_family ? ` (${a.actor_family})` : ''}
        </Text>
      )) : (
        <Text style={typography.small}>
          No activity yet. Host plan changes, invites and team
          messages will show here for the team.
        </Text>
      )}
    </Card>
  );
}
