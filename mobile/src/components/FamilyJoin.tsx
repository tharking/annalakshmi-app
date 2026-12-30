import React, { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { api } from '../api/client';
import type {
  FamilyJoinRequest, FamilySearchResult, IncomingFamilyJoinRequest,
} from '../api/types';
import { useAuth } from '../context/AuthContext';
import { typography } from '../theme';
import {
  Button, Card, Chip, confirmAction, Notice, TextField, ToggleRow,
} from './ui';

/** Find/request to join an existing family, and approve/decline
 * requests to join yours. Search shows family name and adult
 * first names only -- never a phone number. Approval merges
 * the requester's past service into the family. */

const RELATIONSHIPS: { value: string; label: string }[] = [
  { value: 'spouse', label: 'Spouse' },
  { value: 'parent', label: 'Parent' },
  { value: 'sibling', label: 'Sibling' },
  { value: 'other', label: 'Other' },
];

function errText(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

export function FindYourFamilyCard({ onJoined, variant = 'join' }: {
  /** Called after approval is confirmed, so the screen can move on. */
  onJoined?: () => void;
  /** 'duplicate': the signed-in adult already has their own
   * (duplicate) family record and is the only adult with a
   * number in it, so asking to join merges that record in.
   * Copy says so; the search/request flow is the same. */
  variant?: 'join' | 'duplicate';
}) {
  const duplicate = variant === 'duplicate';
  const { refreshSession } = useAuth();
  const [mine, setMine] = useState<FamilyJoinRequest[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<FamilySearchResult[] | null>(null);
  const [picked, setPicked] = useState<FamilySearchResult | null>(null);
  const [relationship, setRelationship] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();

  const loadMine = useCallback(async () => {
    try {
      setMine(await api.myFamilyJoinRequests());
    } catch {
      // Search still works; status shows after the next action.
    }
  }, []);
  useEffect(() => { void loadMine(); }, [loadMine]);

  const latest = mine[0];
  const pending = mine.find((r) => r.status === 'pending');
  const approved = latest?.status === 'approved' ? latest : undefined;

  const search = async () => {
    if (query.trim().length < 3) {
      setError('Type at least 3 letters of the family name.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    setPicked(null);
    try {
      setResults(await api.searchFamilies(query.trim()));
    } catch (e) {
      setError(errText(e, 'Search did not go through. Please try again.'));
    } finally { setBusy(false); }
  };

  const ask = async () => {
    if (!picked) return;
    setBusy(true); setError(undefined);
    try {
      await api.requestJoinFamily({
        family_id: picked.id,
        ...(relationship ? { relationship } : {}),
        ...(message.trim() ? { message: message.trim() } : {}),
      });
      setNotice(`Asked ${picked.name}. An adult in the family can `
        + 'approve on WhatsApp or in the app. We will show their '
        + 'answer here.');
      setResults(null); setPicked(null); setMessage('');
      await loadMine();
    } catch (e) {
      setError(errText(e, 'That request did not go through.'));
    } finally { setBusy(false); }
  };

  const withdraw = async () => {
    if (!pending) return;
    const ok = await confirmAction(
      'Withdraw your request?',
      `${pending.family.name} will no longer see your request. `
      + 'You can ask again later.',
      'Withdraw');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      await api.withdrawFamilyJoinRequest(pending.id);
      setNotice('Request withdrawn.');
      await loadMine();
    } catch (e) {
      setError(errText(e, 'Could not withdraw that request.'));
    } finally { setBusy(false); }
  };

  if (approved) {
    return (
      <Card>
        <Text style={typography.heading}>You are in</Text>
        <Notice tone="success"
          message={`${approved.family.name} approved your request. `
            + 'Your hours and Signups now count with the family, '
            + 'and you sign in with your own number as before.'} />
        <Button title="Continue" loading={busy} onPress={async () => {
          setBusy(true);
          try { await refreshSession(); } finally { setBusy(false); }
          onJoined?.();
        }} />
      </Card>
    );
  }

  if (pending) {
    return (
      <Card>
        <Text style={typography.heading}>Waiting for an answer</Text>
        <Text style={typography.body}>
          You asked to join {pending.family.name}.
          An adult in the family can approve on WhatsApp or in the
          app. Nothing changes until they answer.
        </Text>
        {error ? <Notice message={error} tone="error" /> : null}
        {notice ? <Notice message={notice} tone="success" /> : null}
        <Button title="Check again" variant="secondary" loading={busy}
          onPress={async () => {
            setBusy(true); setError(undefined);
            try { await loadMine(); await refreshSession(); }
            finally { setBusy(false); }
          }} />
        <Button title="Withdraw request" variant="ghost" disabled={busy}
          onPress={() => void withdraw()} />
      </Card>
    );
  }

  return (
    <Card>
      <Text style={typography.heading}>
        {duplicate ? 'Duplicate family?' : 'Already have a family here?'}
      </Text>
      <Text style={typography.body}>
        {duplicate
          ? 'If your family already serves with Annalakshmi under '
            + 'another record, find them and ask to join. An adult '
            + 'in that family approves first. Then your hours and '
            + 'Signups combine with theirs and this duplicate '
            + 'record goes away. Search shows names only, never '
            + 'phone numbers.'
          : 'If your spouse or family already serves with '
            + 'Annalakshmi, find them and ask to join. An adult in '
            + 'the family approves first, then your hours and '
            + 'Signups count together. Search shows names only, '
            + 'never phone numbers.'}
      </Text>
      {latest?.status === 'declined' ? (
        <Notice message={`${latest.family.name} declined your last `
          + (duplicate
            ? 'request. You can search and ask again if that was '
              + 'a mistake, or ask an organizer for help.'
            : 'request. You can register your own family below, '
              + 'or search and ask again if that was a mistake.')} />
      ) : null}
      <TextField label="Family name" value={query}
        onChangeText={setQuery} placeholder="e.g. Sharma"
        hint="Family name, or an adult member's first name." />
      <Button title="Search" variant="secondary" loading={busy}
        onPress={() => void search()} />
      {results !== null && results.length === 0 ? (
        <Notice message={duplicate
          ? 'No family found with that name. Check the spelling, '
            + 'or ask an organizer for help.'
          : 'No family found with that name. Check the spelling, '
            + 'or register your family below.'} />
      ) : null}
      {(results ?? []).map((family) => (
        <View key={String(family.id)} style={{ gap: 4 }}>
          <Text style={typography.body}>
            {family.name}
          </Text>
          {family.adult_first_names.length ? (
            <Text style={typography.small}>
              Adults: {family.adult_first_names.join(', ')}
            </Text>
          ) : null}
          <Button
            title={picked?.id === family.id
              ? `Asking ${family.name}` : `This is my family`}
            variant={picked?.id === family.id ? 'primary' : 'secondary'}
            disabled={busy}
            onPress={() => setPicked(family)} />
        </View>
      ))}
      {picked ? (
        <>
          <Text style={typography.body}>
            How are you related to {picked.name}?
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {RELATIONSHIPS.map((r) => (
              <Chip key={r.value} label={r.label}
                selected={relationship === r.value}
                onPress={() => setRelationship(r.value)} />
            ))}
          </View>
          <TextField label="Note for the family (optional)"
            value={message} onChangeText={setMessage}
            placeholder="e.g. I just signed up with my own number" />
          <Button title={`Ask ${picked.name} to join`} loading={busy}
            onPress={() => void ask()} />
        </>
      ) : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
    </Card>
  );
}

/** Pending requests to join my family. Renders nothing when there
 * are none, so it can sit on the family profile permanently. */
export function IncomingFamilyJoinCard({ onDecided }: {
  onDecided?: () => void;
}) {
  const [requests, setRequests] = useState<IncomingFamilyJoinRequest[]>([]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [minorMarks, setMinorMarks] = useState<Record<string, boolean>>({});

  const load = useCallback(async () => {
    try {
      setRequests(await api.incomingFamilyJoinRequests());
    } catch {
      setRequests([]);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  if (!requests.length && !notice && !error) return null;

  const decide = async (
    request: IncomingFamilyJoinRequest, approve: boolean,
  ) => {
    const ok = await confirmAction(
      approve
        ? `Add ${request.requester_name} to your family?`
        : `Decline ${request.requester_name}?`,
      approve
        ? 'They will sign in with their own number and see your '
          + 'family profile. Their hours and Signups combine with '
          + 'yours and their duplicate record goes away. This '
          + 'cannot be undone.'
        : 'Nothing changes for either of you. They can register '
          + 'their own family, or ask again later.',
      approve ? 'Approve' : 'Decline',
      approve ? undefined : { destructive: true });
    if (!ok) return;
    setBusyId(String(request.id)); setError(undefined);
    try {
      await api.decideFamilyJoinRequest(
        request.id, approve,
        approve && Boolean(minorMarks[String(request.id)]));
      setNotice(approve
        ? `${request.requester_name} is now part of your family.`
        : `Declined ${request.requester_name}.`);
      await load();
      onDecided?.();
    } catch (e) {
      setError(errText(e, 'That did not go through. Please try again.'));
      await load();
    } finally { setBusyId(undefined); }
  };

  const joiningText = (r: IncomingFamilyJoinRequest) => {
    const parts = [`${r.adults_joining} adult${r.adults_joining === 1 ? '' : 's'}`];
    if (r.children_joining) {
      parts.push(`${r.children_joining} child${r.children_joining === 1 ? '' : 'ren'}`);
    }
    return parts.join(' and ') + ' would join';
  };

  return (
    <Card>
      <Text style={typography.heading}>Asked to join your family</Text>
      {requests.map((request) => (
        <View key={String(request.id)} style={{ gap: 4 }}>
          <Text style={typography.body}>
            {request.requester_name} signed up and asked to join
            your family. {joiningText(request)}.
          </Text>
          {request.message ? (
            <Text style={typography.small}>
              “{request.message}”
            </Text>
          ) : null}
          <Text style={typography.small}>
            Approve only if this is your family member. You can also
            answer from the WhatsApp message we sent.
          </Text>
          <ToggleRow
            label={`${request.requester_name} is under 18`}
            value={Boolean(minorMarks[String(request.id)])}
            onChange={(v) => setMinorMarks((prev) => ({
              ...prev, [String(request.id)]: v }))} />
          <Button title={`Approve ${request.requester_name}`}
            loading={busyId === String(request.id)}
            onPress={() => void decide(request, true)} />
          <Button title="Decline" variant="secondary"
            disabled={busyId === String(request.id)}
            onPress={() => void decide(request, false)} />
        </View>
      ))}
      {error ? <Notice message={error} tone="error" /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
    </Card>
  );
}

// CI trigger: family join requests.
