import React, { useEffect, useState } from 'react';
import { Platform, Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { api } from '../api/client';
import type { HoursReport, Id, SignupAttendance, VolunteerHoursEntry } from '../api/types';
import { DateField } from '../components/DateField';
import {
  Button, Card, Chip, ErrorState, Loading, Notice, Screen, TextField,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { formatDate, localTodayISO } from '../utils/format';
import { hoursCsv } from '../utils/hoursCsv';

const chips = { flexDirection: 'row' as const, flexWrap: 'wrap' as const, gap: 8 };

/** Loads one page at a time; "Load more" appends the next. */
function usePages<T>(fetch: (offset: number) => Promise<{ results: T[]; next_offset: number | null }>,
  deps: unknown[] = []) {
  const [rows, setRows] = useState<T[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const load = async (offset: number) => {
    setLoading(true); setError(undefined);
    try {
      const page = await fetch(offset);
      setRows((old) => (offset ? [...old, ...page.results] : page.results));
      setNext(page.next_offset);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally { setLoading(false); }
  };
  useEffect(() => { void load(0); }, deps);
  const footer = (
    <>
      {loading ? <Loading /> : null}
      {error ? <ErrorState message={error} onRetry={() => void load(0)} /> : null}
      {next !== null && !loading
        ? <Button title="Load more" variant="secondary" onPress={() => void load(next)} />
        : null}
    </>
  );
  return { rows, footer, empty: !loading && !error && !rows.length, reload: () => load(0) };
}

/** Runs a save, shows its error, then refreshes. */
function useAction(after: () => unknown) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true); setError(undefined);
    try {
      await action();
      await after();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally { setBusy(false); }
  };
  const notice = error ? <Notice tone="error" message={error} /> : null;
  return { busy, run, notice };
}

function AttendancePeople({ signup, busy, run }: {
  signup: SignupAttendance; busy: boolean;
  run: (action: () => Promise<unknown>) => void;
}) {
  return (
    <View style={chips}>
      {signup.people.map((p) => (p.can_change ? (
        <Chip key={p.entry} label={p.name} selected={p.attended}
          onPress={busy ? () => {} : () => run(() => api.setAttended(p.entry, !p.attended))} />
      ) : (
        <Text key={p.entry} style={typography.small}>
          {p.name}{p.attended ? ' (attended)' : ' (absent)'}
        </Text>
      )))}
    </View>
  );
}

/** On the Signup page: who attended. Hidden until hours exist. */
export function SignupAttendanceCard({ shiftId }: { shiftId: Id }) {
  const data = useAsync(() => api.signupAttendance({ shift: shiftId }), [String(shiftId)]);
  const { busy, run, notice } = useAction(() => data.reload());
  const signup = data.data?.results[0];
  if (!signup) return null;
  return (
    <Card>
      <Text style={typography.heading}>Who attended</Text>
      <Text style={typography.small}>
        Everyone counts by default. Uncheck anyone who did not come.
      </Text>
      {notice}
      <AttendancePeople signup={signup} busy={busy} run={run} />
    </Card>
  );
}

/** Profile row only: nothing is fetched until it is opened. */
export function VolunteerHoursCard() {
  const navigation = useNavigation<any>();
  return (
    <Button title="Volunteer hours" variant="secondary"
      onPress={() => navigation.navigate('VolunteerHours')} />
  );
}

/** Service history box: family and individual totals. */
export function HoursSummaryCard() {
  const navigation = useNavigation<any>();
  const year = Number(localTodayISO().slice(0, 4));
  const report = useAsync(() => api.hoursReport(year), [year]);
  const data = report.data;
  return (
    <Card>
      <Text style={typography.heading}>Volunteer Hours</Text>
      {report.loading ? <Loading />
        : report.error ? <ErrorState message={report.error} onRetry={report.reload} />
        : data ? (
          <>
            <Text style={typography.body}>
              Family: {Number(data.family_total)} hours in {year} · {Number(data.family_all_time)} all time
            </Text>
            {data.people.map((p) => (
              <Text key={p.member} style={typography.small}>
                {p.name}: {Number(p.total)} in {year} · {Number(p.all_time)} all time
              </Text>
            ))}
          </>
        ) : null}
      <Button title="Yearly report and attendance" variant="secondary"
        onPress={() => navigation.navigate('VolunteerHours')} />
    </Card>
  );
}

/** Yearly totals per person, with export. */
export function VolunteerHoursScreen() {
  const navigation = useNavigation<any>();
  const thisYear = Number(localTodayISO().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const report = useAsync(() => api.hoursReport(year), [year]);
  const [note, setNote] = useState<string>();

  const exportCsv = async (data: HoursReport) => {
    const csv = hoursCsv(data);
    try {
      if (Platform.OS === 'web') {
        const g = globalThis as any;
        const link = g.document.createElement('a');
        link.href = g.URL.createObjectURL(new g.Blob([csv], { type: 'text/csv' }));
        link.download = `volunteer-hours-${data.year}.csv`;
        link.click();
      } else {
        await Share.share({ message: csv });
      }
    } catch {
      setNote('Could not export. Please try again.');
    }
  };

  return (
    <Screen onRefresh={() => void report.reload()}>
      <Text style={typography.title}>Volunteer hours</Text>
      <View style={chips}>
        {[thisYear, thisYear - 1, thisYear - 2].map((y) => (
          <Chip key={y} label={String(y)} selected={y === year} onPress={() => setYear(y)} />
        ))}
      </View>
      {note ? <Notice tone="error" message={note} /> : null}
      {report.loading ? <Loading />
        : report.error ? <ErrorState message={report.error} onRetry={report.reload} />
        : report.data?.people.map((p) => (
          <Card key={p.member}>
            <Text style={typography.heading}>{p.name}: {Number(p.total)} hours</Text>
            <Text style={typography.small}>{p.entries.length} entries in {year}</Text>
          </Card>
        ))}
      <Text style={typography.small}>
        Each Signup counts 3 hours per person, whether hosting, cooking or delivering.
      </Text>
      {report.data ? (
        <Button title="Export (CSV)" onPress={() => void exportCsv(report.data!)} />
      ) : null}
      <Button title="Check attendance" variant="secondary"
        onPress={() => navigation.navigate('HoursAttendance', { year })} />
      <Button title="Add other service" variant="secondary"
        onPress={() => navigation.navigate('HoursAdd')} />
      <Button title="Coordinator review" variant="secondary"
        onPress={() => navigation.navigate('HoursReview')} />
    </Screen>
  );
}

export function HoursAttendanceScreen({ route }: { route: { params?: { year?: number } } }) {
  const year = route.params?.year;
  const list = usePages((offset) => api.signupAttendance({ year, offset }), [year]);
  const { busy, run, notice } = useAction(list.reload);
  return (
    <Screen>
      <Text style={typography.small}>Uncheck anyone who did not attend.</Text>
      {notice}
      {list.rows.map((s) => (
        <Card key={s.shift}>
          <Text style={typography.heading}>{s.shelter} · {formatDate(s.date)}</Text>
          <AttendancePeople signup={s} busy={busy} run={run} />
        </Card>
      ))}
      {list.empty ? <Text style={typography.small}>No completed Signups.</Text> : null}
      {list.footer}
    </Screen>
  );
}

export function HoursAddScreen() {
  const [members, setMembers] = useState<{ id: Id; name: string }[]>([]);
  const list = usePages(async (offset) => {
    const page = await api.volunteerHours(offset);
    setMembers(page.members);
    return page;
  });
  const { busy, run, notice } = useAction(list.reload);
  const [editing, setEditing] = useState<Id>();
  const [member, setMember] = useState<Id>();
  const [date, setDate] = useState(localTodayISO());
  const [hours, setHours] = useState('');
  const [description, setDescription] = useState('');
  const clear = () => {
    setEditing(undefined); setMember(undefined); setHours('');
    setDescription(''); setDate(localTodayISO());
  };
  const edit = (r: VolunteerHoursEntry) => {
    setEditing(r.id); setMember(r.member); setDate(r.date);
    setHours(r.hours); setDescription(r.description);
  };
  return (
    <Screen>
      {notice}
      <Card>
        <Text style={typography.heading}>
          {editing ? 'Edit entry' : 'Service that was not a Signup'}
        </Text>
        <View style={chips}>
          {members.map((m) => (
            <Chip key={m.id} label={m.name} selected={member === m.id}
              onPress={() => setMember(m.id)} />
          ))}
        </View>
        <DateField label="Date" value={date} onChange={setDate} />
        <TextField label="Hours" value={hours} onChangeText={setHours} keyboardType="decimal-pad" />
        <TextField label="What did you do?" value={description}
          onChangeText={setDescription} maxLength={200} />
        <Button title={editing ? 'Save changes' : 'Send for approval'} loading={busy}
          disabled={!member || !hours || !description.trim()}
          onPress={() => void run(async () => {
            const body = { member: member!, date, hours, description };
            if (editing) await api.editVolunteerHours(editing, body);
            else await api.addVolunteerHours(body);
            clear();
          })} />
        {editing ? <Button title="Cancel edit" variant="secondary" onPress={clear} /> : null}
      </Card>
      {list.rows.map((r) => (
        <Card key={r.id}>
          <Text style={typography.body}>{r.member_name} · {r.hours} hours · {r.status}</Text>
          <Text style={typography.small}>{formatDate(r.date)} · {r.description}</Text>
          {r.status === 'pending' ? (
            <>
              <Button title="Edit" variant="secondary" disabled={busy} onPress={() => edit(r)} />
              <Button title="Withdraw" variant="secondary" disabled={busy}
                onPress={() => void run(async () => {
                  await api.withdrawVolunteerHours(r.id);
                  if (editing === r.id) clear();
                })} />
            </>
          ) : null}
        </Card>
      ))}
      {list.footer}
    </Screen>
  );
}

export function HoursReviewScreen() {
  const [tab, setTab] = useState<'pending' | 'signups'>('pending');
  const list = usePages(
    (offset) => (tab === 'pending' ? api.pendingVolunteerHours(offset) : api.adjustableHours(offset)),
    [tab]);
  const { busy, run, notice } = useAction(list.reload);
  const [hours, setHours] = useState<Record<string, string>>({});
  const [reason, setReason] = useState<Record<string, string>>({});
  return (
    <Screen>
      <View style={chips}>
        <Chip label="Waiting" selected={tab === 'pending'} onPress={() => setTab('pending')} />
        <Chip label="Signup hours" selected={tab === 'signups'} onPress={() => setTab('signups')} />
      </View>
      {notice}
      {list.rows.map((r) => (
        <Card key={r.id}>
          <Text style={typography.body}>{r.member_name} · {r.hours} hours</Text>
          <Text style={typography.small}>{formatDate(r.date)} · {r.description}</Text>
          {tab === 'pending' ? (
            <>
              <Button title="Approve" disabled={busy}
                onPress={() => void run(() => api.reviewVolunteerHours(r.id, 'approve'))} />
              <Button title="Reject" variant="secondary" disabled={busy}
                onPress={() => void run(() => api.reviewVolunteerHours(r.id, 'reject'))} />
            </>
          ) : (
            <>
              <TextField label="New hours" value={hours[r.id] ?? ''} keyboardType="decimal-pad"
                onChangeText={(t: string) => setHours({ ...hours, [r.id]: t })} />
              <TextField label="Reason" value={reason[r.id] ?? ''} maxLength={200}
                onChangeText={(t: string) => setReason({ ...reason, [r.id]: t })} />
              <Button title="Save change" variant="secondary"
                disabled={busy || !hours[r.id] || !reason[r.id]?.trim()}
                onPress={() => void run(() => api.adjustHours(r.id, hours[r.id], reason[r.id]))} />
            </>
          )}
        </Card>
      ))}
      {list.empty ? <Text style={typography.small}>Nothing to review.</Text> : null}
      {list.footer}
    </Screen>
  );
}
