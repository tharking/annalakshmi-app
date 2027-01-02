import React, { useEffect, useState } from 'react';
import { Text } from 'react-native';
import { api } from '../api/client';
import type { Shift } from '../api/types';
import { Button, Card, Notice, TextField } from './ui';
import { typography } from '../theme';

type Activity = {
  activity: { id: string; kind: string; summary: string;
    actor_family?: string | null; created_at: string }[];
  messages_remaining_today: number;
  can_message_team: boolean;
};

/** Message your team (Simplify 5, Kamal Jan 1 2027): free text
 * from any team member or organizer, shown in each team
 * family's Messages list with push. Ring 2 only, never Feed
 * or WhatsApp. */
export function MessageTeamCard({ s }: { s: Shift }) {
  const id = s.primary_shift_id ?? s.id;
  const [data, setData] = useState<Activity | undefined>();
  const [text, setText] = useState('');
  const [notice, setNotice] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const load = () => {
    void api.shiftActivity(id).then(setData)
      .catch(() => setData(undefined));
  };
  useEffect(load, [String(id)]);
  if (!data) return null;
  const send = async () => {
    if (!text.trim()) return;
    setBusy(true); setNotice(undefined);
    try {
      const r = await api.messageTeam(id, text.trim());
      setData(r);
      setText('');
      setNotice('Message sent to your team. It shows in their '
        + 'Messages list.');
    } catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'Message could not be sent.');
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Message your team</Text>
      {data.can_message_team ? (
        <>
          <TextField label="Message" multiline value={text}
            onChangeText={setText}
            placeholder="Running 15 min late, pickup at 11:30" />
          <Text style={typography.small}>
            Goes to your Signup team in the app and by push.
            {' '}{data.messages_remaining_today} left today.
          </Text>
          {notice ? <Notice message={notice} /> : null}
          <Button title="Send to team" loading={busy}
            onPress={() => void send()} />
        </>
      ) : (
        <Text style={typography.small}>
          Team members can message each other here.
        </Text>
      )}
    </Card>
  );
}
