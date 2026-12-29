import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { api } from '../api/client';
import type { Id, VolunteerHoursEntry } from '../api/types';
import {
  Button, Card, Chip, ErrorState, Loading, Notice, Screen, TextField,
} from '../components/ui';
import { DateField } from '../components/DateField';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { formatDate, localTodayISO } from '../utils/format';

const approvedTotals = (rows: VolunteerHoursEntry[]) => {
  const totals: Record<string, { name: string; hours: number }> = {};
  rows.filter((r) => r.status === 'approved').forEach((r) => {
    const t = totals[r.member] ?? { name: r.member_name, hours: 0 };
    t.hours += Number(r.hours);
    totals[r.member] = t;
  });
  return Object.entries(totals);
};

/** Shown on the Profile tab: approved hours for each person. */
export function VolunteerHoursCard() {
  const navigation = useNavigation<any>();
  const mine = useAsync(() => api.volunteerHours(), [], { pollMs: 30000 });
  const totals = approvedTotals(mine.data ?? []);
  return (
    <Card>
      <Text style={typography.heading}>Volunteer hours</Text>
      {mine.loading ? <Loading />
        : mine.error ? <Text style={typography.small}>{mine.error}</Text>
        : totals.length === 0
          ? <Text style={typography.small}>No approved hours yet.</Text>
          : totals.map(([id, t]) => (
            <Text key={id} style={typography.body}>{t.name}: {t.hours} hours</Text>
          ))}
      <Button title="Add or review hours"
        onPress={() => navigation.navigate('VolunteerHours')} />
    </Card>
  );
}

export function VolunteerHoursScreen() {
  const family = useAsync(() => api.myFamily());
  const mine = useAsync(() => api.volunteerHours());
  const pending = useAsync(() => api.pendingVolunteerHours());
  const signups = useAsync(() => api.signupHours());
  const adjustable = useAsync(() => api.adjustableHours());
  const [newHours, setNewHours] = useState<Record<string, string>>({});
  const [member, setMember] = useState<Id>();
  const [date, setDate] = useState(localTodayISO());
  const [hours, setHours] = useState('');
  const [description, setDescription] = useState('');
  const [editing, setEditing] = useState<Id>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true); setError(undefined);
    try {
      await action();
      mine.reload(); pending.reload(); signups.reload(); adjustable.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally { setBusy(false); }
  };

  const clearForm = () => {
    setEditing(undefined); setHours(''); setDescription('');
    setDate(localTodayISO()); setMember(undefined);
  };
  const startEdit = (r: VolunteerHoursEntry) => {
    setEditing(r.id); setMember(r.member); setDate(r.date);
    setHours(r.hours); setDescription(r.description); setError(undefined);
  };

  return (
    <Screen>
      <Text style={typography.title}>Volunteer hours</Text>
      {error ? <Notice tone="error" message={error} /> : null}
      {signups.error ? <ErrorState message={signups.error} onRetry={signups.reload} /> : null}
      {signups.data?.map((s) => (
        <Card key={s.shift}>
          <Text style={typography.heading}>{s.shelter} · {formatDate(s.date)}</Text>
          <Text style={typography.small}>
            Tap everyone who helped. Each person gets 3 hours.
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {family.data?.members?.map((m) => (
              <Chip key={m.id} label={m.name} selected={s.members.includes(m.id!)}
                onPress={() => run(async () => {
                  const entry = mine.data?.find(
                    (r) => r.shift === s.shift && r.member === m.id);
                  if (entry) await api.withdrawVolunteerHours(entry.id);
                  else await api.markSignupHelper(s.shift, m.id!);
                })} />
            ))}
          </View>
        </Card>
      ))}
      <Card>
        <Text style={typography.heading}>{editing ? 'Edit hours' : 'Add other service (not a Signup)'}</Text>
        {family.loading ? <Loading />
          : !family.data?.members?.length
            ? <Text style={typography.small}>Set up your family first.</Text>
            : (
              <>
                <Text style={typography.small}>Who volunteered?</Text>
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                  {family.data.members.map((m) => (
                    <Chip key={m.id} label={m.name} selected={member === m.id}
                      onPress={() => setMember(m.id)} />
                  ))}
                </View>
                <DateField label="Date" value={date} onChange={setDate} />
                <TextField label="Hours" value={hours} onChangeText={setHours}
                  keyboardType="decimal-pad" />
                <TextField label="What did you do?" value={description}
                  onChangeText={setDescription} maxLength={200} />
                <Button title={editing ? 'Save changes' : 'Send for approval'} loading={busy}
                  disabled={!member || !hours || !description.trim()}
                  onPress={() => run(async () => {
                    const body = {
                      member: member!, date, hours, description: description.trim(),
                    };
                    if (editing) await api.editVolunteerHours(editing, body);
                    else await api.addVolunteerHours(body);
                    clearForm();
                  })} />
                {editing ? (
                  <Button title="Cancel edit" variant="secondary" onPress={clearForm} />
                ) : null}
              </>
            )}
      </Card>
      {pending.data?.length ? (
        <>
          <Text style={typography.heading}>Waiting for your approval</Text>
          {pending.data.map((r) => (
            <Card key={r.id}>
              <Text style={typography.body}>{r.member_name} · {r.hours} hours</Text>
              <Text style={typography.small}>{formatDate(r.date)} · {r.description}</Text>
              <Button title="Approve" disabled={busy}
                onPress={() => run(() => api.reviewVolunteerHours(r.id, 'approve'))} />
              <Button title="Reject" variant="secondary" disabled={busy}
                onPress={() => run(() => api.reviewVolunteerHours(r.id, 'reject'))} />
            </Card>
          ))}
        </>
      ) : null}
      {adjustable.data?.length ? (
        <>
          <Text style={typography.heading}>Adjust Signup hours</Text>
          {adjustable.data.map((r) => (
            <Card key={r.id}>
              <Text style={typography.body}>{r.member_name} · {r.hours} hours</Text>
              <Text style={typography.small}>{formatDate(r.date)} · {r.description}</Text>
              <TextField label="New hours" value={newHours[r.id] ?? ''}
                keyboardType="decimal-pad"
                onChangeText={(t: string) => setNewHours({ ...newHours, [r.id]: t })} />
              <Button title="Save hours" variant="secondary"
                disabled={busy || !newHours[r.id]}
                onPress={() => run(async () => {
                  await api.adjustHours(r.id, newHours[r.id]);
                  setNewHours({ ...newHours, [r.id]: '' });
                })} />
            </Card>
          ))}
        </>
      ) : null}
      <Text style={typography.heading}>Your family&apos;s entries</Text>
      {mine.loading ? <Loading />
        : mine.error ? <ErrorState message={mine.error} onRetry={mine.reload} />
        : !mine.data?.length ? <Text style={typography.small}>Nothing yet.</Text>
        : mine.data.map((r) => (
          <Card key={r.id}>
            <Text style={typography.body}>{r.member_name} · {r.hours} hours · {r.status}</Text>
            <Text style={typography.small}>{formatDate(r.date)} · {r.description}</Text>
            {r.status === 'pending' ? (
              <>
                <Button title="Edit" variant="secondary" disabled={busy}
                  onPress={() => startEdit(r)} />
                <Button title="Withdraw" variant="secondary" disabled={busy}
                  onPress={() => run(async () => {
                    await api.withdrawVolunteerHours(r.id);
                    if (editing === r.id) clearForm();
                  })} />
              </>
            ) : null}
          </Card>
        ))}
    </Screen>
  );
}
