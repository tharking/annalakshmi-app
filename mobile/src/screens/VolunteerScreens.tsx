import React, { useEffect, useState } from 'react';
import { Image, Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';
import { api } from '../api/client';
import type { Id, InviteMenuItem, Offer, Replacement, Shift, ShiftRole } from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, Screen, TextField, ToggleRow,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, looksLikePhone } from '../utils/format';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);
const ROLE_LABEL: Record<ShiftRole, string> = {
  cook: 'Cook', delivery: 'Delivery', cook_delivery: 'Cook + delivery',
};

/** Volunteer: open shifts in the selected program + apply. Applying
 * creates a pending application; the coordinator approves. */
export function OpenShiftsScreen() {
  const navigation = useNav();
  const { currentProgram, isVolunteer } = useAuth();
  const slug = currentProgram?.slug;
  const shifts = useAsync(() => api.shifts(slug), [slug]);
  const applications = useAsync(() => api.myApplications());
  const [busyKey, setBusyKey] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const apply = async (shift: Shift, role: ShiftRole) => {
    setBusyKey(`${shift.id}:${role}`); setError(undefined); setNotice(undefined);
    try {
      await api.applyForShift(shift.id, role);
      setNotice(`Application sent for ${ROLE_LABEL[role]} on ${formatDate(shift.date)}. `
        + 'The shelter coordinator approves applications — this is not an auto-assignment.');
      await applications.reload();
    } catch (e) { setError(errText(e, 'Could not apply for that shift.')); }
    finally { setBusyKey(undefined); }
  };

  const today = new Date().toISOString().slice(0, 10);
  const open = (shifts.data ?? []).filter((s) =>
    s.status !== 'completed' && s.status !== 'cancelled'
    && (!s.date || s.date >= today)
    && (!s.cook_family || !s.delivery_family));
  const myPending = new Set((applications.data ?? [])
    .filter((a) => a.status === 'pending')
    .map((a) => `${a.shift}:${a.role}`));

  return (
    <Screen>
      <Text style={typography.title}>Open shifts</Text>
      <Text style={typography.body}>
        {currentProgram?.brand_name ?? currentProgram?.name} shifts with an
        open cook or delivery slot. Apply and the coordinator confirms.
      </Text>
      {!isVolunteer ? (
        <Notice message="You are not a volunteer in this program, so you cannot apply. Join as a volunteer family first." tone="error" />
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {shifts.loading ? <Loading />
        : shifts.error ? <ErrorState message={shifts.error} onRetry={shifts.reload} />
        : open.length === 0
          ? <EmptyState title="No open shifts right now"
              message="Join a shelter waitlist, check replacements, or join a cooking party." />
          : open.map((s) => {
            const roles: ShiftRole[] = [];
            if (!s.cook_family && !s.delivery_family) roles.push('cook_delivery');
            if (!s.cook_family) roles.push('cook');
            if (!s.delivery_family) roles.push('delivery');
            return (
              <Card key={String(s.id)}>
                <Text style={typography.heading}>{s.shelter?.name ?? 'Shelter shift'}</Text>
                <Text style={typography.body}>
                  {formatDate(s.date)}
                  {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
                  {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
                </Text>
                <Text style={typography.small}>
                  Cook: {s.cook_family?.name ?? 'open'} · Delivery:{' '}
                  {s.delivery_family?.name ?? 'open'}
                </Text>
                {roles.map((role) => (
                  myPending.has(`${s.id}:${role}`)
                    ? <Chip key={role} label={`${ROLE_LABEL[role]} application pending`} selected />
                    : (
                      <Button key={role} variant="secondary"
                        title={`Apply: ${ROLE_LABEL[role]}`}
                        disabled={!isVolunteer}
                        loading={busyKey === `${s.id}:${role}`}
                        onPress={() => void apply(s, role)} />
                    )
                ))}
              </Card>
            );
          })}
      <Button title="My applications" variant="ghost"
        onPress={() => navigation.navigate('MyApplications')} />
      <Button title="Open replacements" variant="ghost"
        onPress={() => navigation.navigate('Replacements')} />
    </Screen>
  );
}

export function MyApplicationsScreen() {
  const applications = useAsync(() => api.myApplications());
  return (
    <Screen>
      <Text style={typography.title}>My applications</Text>
      <Text style={typography.small}>
        Pending applications wait for the shelter coordinator. Approval
        assigns the slot; you will also hear on WhatsApp.
      </Text>
      {applications.loading ? <Loading />
        : applications.error
          ? <ErrorState message={applications.error} onRetry={applications.reload} />
          : (applications.data ?? []).length === 0
            ? <EmptyState title="No applications yet"
                message="Apply for an open shift and it will show here." />
            : (applications.data ?? []).map((a) => (
              <Card key={String(a.id)}>
                <Text style={typography.body}>
                  {a.shelter_name ?? 'Shelter'} · {formatDate(a.shift_date)}
                </Text>
                <Text style={typography.small}>
                  {ROLE_LABEL[a.role] ?? a.role}
                  {a.rejection_reason ? ` · ${a.rejection_reason}` : ''}
                </Text>
                <Chip label={a.status} selected={a.status === 'approved'} />
              </Card>))}
    </Screen>
  );
}

/** Replacements: claim open ones; confirm/decline claims on my shift;
 * coordinators/supervisors can confirm for their shelter/program. */
export function ReplacementsScreen() {
  const { currentProgram, isVolunteer, isSupervisor, coordinatorShelterIds } = useAuth();
  const slug = currentProgram?.slug;
  const open = useAsync(() => api.replacements(slug, 'open'), [slug]);
  const claimed = useAsync(() => api.replacements(slug, 'claimed'), [slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (id: Id, fn: () => Promise<unknown>, done: string) => {
    setBusyId(String(id)); setError(undefined); setNotice(undefined);
    try {
      await fn();
      setNotice(done);
      await open.reload(); await claimed.reload();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };
  const canConfirm = (r: Replacement) => Boolean(r.is_mine || isSupervisor
    || (r.shelter?.id && coordinatorShelterIds.includes(String(r.shelter.id))));

  const card = (r: Replacement) => (
    <Card key={String(r.id)}>
      <Text style={typography.heading}>{r.shelter?.name ?? 'Shelter shift'}</Text>
      <Text style={typography.body}>
        {formatDate(r.shift_date)}
        {r.meals_needed ? ` · ${r.meals_needed} meals` : ''}
        {r.role ? ` · ${r.role}` : ''}
      </Text>
      <Text style={typography.small}>
        {r.requested_by_family?.name ?? 'A family'} needs a replacement
        {r.claimed_by_family ? ` · claimed by ${r.claimed_by_family.name}` : ''}
        {r.is_mine ? ' · your shift' : ''}
      </Text>
      {r.note ? <Text style={typography.small}>“{r.note}”</Text> : null}
      <Chip label={r.status} selected={r.status === 'claimed'} />
      {r.status === 'open' && !r.is_mine && isVolunteer ? (
        <Button title="Claim this shift" loading={busyId === String(r.id)}
          onPress={() => void act(r.id, () => api.claimReplacement(r.id),
            'Claim sent. The original family (or coordinator) confirms the swap; they stay assigned until then.')} />
      ) : null}
      {r.status === 'claimed' && canConfirm(r) ? (
        <>
          <Button title="Confirm replacement" loading={busyId === String(r.id)}
            onPress={() => void act(r.id, () => api.confirmReplacement(r.id),
              'Replacement confirmed. The assignment has moved.')} />
          <Button title="Decline claim" variant="danger"
            disabled={busyId === String(r.id)}
            onPress={() => void act(r.id, () => api.declineReplacementClaim(r.id),
              'Claim declined. The replacement is open again.')} />
        </>
      ) : null}
      {r.is_mine && r.status !== 'confirmed' ? (
        <Button title="Cancel my replacement request" variant="ghost"
          disabled={busyId === String(r.id)}
          onPress={() => void act(r.id, () => api.cancelReplacement(r.id),
            'Replacement request cancelled. Your family keeps the shift.')} />
      ) : null}
    </Card>
  );

  return (
    <Screen>
      <Text style={typography.title}>Replacements</Text>
      <Text style={typography.body}>
        A family asking for a replacement stays assigned until a claim is
        confirmed, so a shift is never silently unstaffed. First claim wins.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Text style={typography.heading}>Open</Text>
      {open.loading ? <Loading />
        : open.error ? <ErrorState message={open.error} onRetry={open.reload} />
        : (open.data ?? []).length === 0
          ? <EmptyState title="No open replacements" />
          : (open.data ?? []).map(card)}
      <Text style={typography.heading}>Claimed, awaiting confirmation</Text>
      {claimed.loading ? <Loading />
        : claimed.error ? <ErrorState message={claimed.error} onRetry={claimed.reload} />
        : (claimed.data ?? []).length === 0
          ? <EmptyState title="No claimed replacements" />
          : (claimed.data ?? []).map(card)}
    </Screen>
  );
}

/** Volunteer: join/leave shelters in the selected program. Joined
 * state comes from GET /me/shelter-mappings/ (server truth, left
 * shelters included with joined=false), refreshed after every
 * join/leave. */
export function MySheltersScreen() {
  const { currentProgram, isVolunteer } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const mappings = useAsync(
    () => (slug ? api.myShelterMappings(slug) : Promise.resolve([])), [slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const byShelter = new Map(
    (mappings.data ?? []).map((m) => [String(m.shelter_id), m]));
  const toggle = async (shelterId: Id, name: string, join: boolean) => {
    setBusyId(String(shelterId)); setError(undefined); setNotice(undefined);
    try {
      if (join) await api.joinShelter(shelterId);
      else await api.leaveShelter(shelterId);
      await mappings.reload();
      setNotice(join
        ? `Joined ${name}. Scheduling can now offer your family its shifts.`
        : `Left ${name}. You can rejoin any time.`);
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };

  return (
    <Screen>
      <Text style={typography.title}>My shelters</Text>
      <Text style={typography.body}>
        Join the shelters your family wants to serve in{' '}
        {currentProgram?.brand_name ?? currentProgram?.name}.
      </Text>
      {!isVolunteer ? (
        <Notice message="Join this program as a volunteer family before picking shelters." tone="error" />
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {shelters.loading || mappings.loading ? <Loading />
        : shelters.error ? <ErrorState message={shelters.error} onRetry={shelters.reload} />
        : mappings.error ? <ErrorState message={mappings.error} onRetry={mappings.reload} />
        : (shelters.data ?? []).length === 0
          ? <EmptyState title="No shelters in this program yet" />
          : (shelters.data ?? []).map((s) => {
            const mapping = byShelter.get(String(s.id));
            const isJoined = Boolean(mapping?.joined ?? mapping?.is_active);
            return (
              <Card key={String(s.id)}>
                <Text style={typography.heading}>{s.name}</Text>
                <Text style={typography.small}>
                  {[s.city, s.area].filter(Boolean).join(' · ')}
                  {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
                </Text>
                {isJoined ? <Chip label="Joined" selected /> : null}
                {isJoined && mapping?.preferred
                  ? <Chip label="Preferred" selected /> : null}
                <Button
                  title={isJoined ? `Leave ${s.name}` : `Join ${s.name}`}
                  variant={isJoined ? 'danger' : 'primary'}
                  disabled={!isVolunteer}
                  loading={busyId === String(s.id)}
                  onPress={() => void toggle(s.id, s.name, !isJoined)} />
              </Card>
            );
          })}
    </Screen>
  );
}

/** Host invite card + join requests + photo entry. Phone-only hosts
 * use the secure WhatsApp action link instead — hosting never forces
 * account creation; coordinators can mint/share that link here. */
export function PartyDetailScreen(
  { route }: { route: { params: { partyId: Id } } },
) {
  const navigation = useNav();
  const { isVolunteer, isSupervisor, isCoordinator } = useAuth();
  const partyId = route.params.partyId;
  const party = useAsync(() => api.party(partyId), [partyId]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await party.reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  if (party.loading) return <Screen><Loading /></Screen>;
  if (party.error || !party.data) {
    return <Screen><ErrorState message={party.error ?? 'Party not found.'}
      onRetry={party.reload} /></Screen>;
  }
  const p = party.data;
  const card = p.invite_card;
  const isHost = Boolean(card?.is_host);
  const menu: InviteMenuItem[] = card?.menu ?? (p.menu_items ?? []);
  const joinRequests = p.join_requests ?? [];
  const spotsLeft = card?.spots_left
    ?? (p.capacity_guests !== undefined
      ? Math.max(0, p.capacity_guests - (p.accepted_guest_count ?? 0))
      : undefined);

  const shareInvite = async () => {
    const lines = [
      `Cooking party invite — ${p.title ?? 'Annalakshmi'}`,
      `${formatDate(card?.date ?? p.date)}${p.start_time ? ` · ${formatTime(p.start_time)}` : ''}`,
      card?.shelter ? `For ${card.shelter.name}` : '',
      `Host: ${p.host_family?.name ?? 'host family'}`,
      menu.length
        ? `Menu: ${menu.map((m) => `${m.name ?? 'item'}${m.batches_needed ? ` × ${m.batches_needed} batch(es)` : ''}`).join(', ')}`
        : '',
      card?.meals_needed ? `${card.meals_needed} meals` : '',
      spotsLeft !== undefined ? `${spotsLeft} guest spot(s) open` : '',
      // Address only when the API sent it to us (host/accepted/coordinator).
      p.address ? `Address: ${p.address}` : 'Address shared after the host accepts your request.',
    ].filter(Boolean);
    await Share.share({ message: lines.join('\n') });
  };

  return (
    <Screen>
      <Text style={typography.title}>{p.title ?? 'Cooking party'}</Text>
      <Card>
        <Text style={typography.heading}>Invite card</Text>
        <Text style={typography.body}>
          {formatDate(card?.date ?? p.date)}
          {p.start_time ? ` · ${formatTime(p.start_time)}` : ''}
        </Text>
        {card?.shelter
          ? <Text style={typography.body}>Serving {card.shelter.name}
              {card.shelter.city ? `, ${card.shelter.city}` : ''}</Text> : null}
        <Text style={typography.body}>
          Host: {p.host_family?.name ?? 'host family'}{isHost ? ' (you)' : ''}
        </Text>
        {card?.meals_needed
          ? <Text style={typography.body}>{card.meals_needed} meals needed</Text> : null}
        {spotsLeft !== undefined
          ? <Text style={typography.small}>{spotsLeft} guest spot(s) open</Text> : null}
        {p.address
          ? <Text style={typography.body}>Address: {p.address}</Text>
          : <Text style={typography.small}>
              Address is shared only after the host accepts your request.
            </Text>}
        {p.notes ? <Text style={typography.small}>{p.notes}</Text> : null}
        <Button title="Share invite card" variant="secondary"
          onPress={() => void shareInvite()} />
      </Card>
      <Text style={typography.heading}>Menu and quantities</Text>
      {menu.length === 0
        ? <EmptyState title="Menu to be confirmed"
            message="The coordinator publishes the menu before the shift." />
        : menu.map((m) => (
          <Card key={String(m.id)}>
            <Text style={typography.body}>{m.name ?? 'Menu item'}</Text>
            <Text style={typography.small}>
              {m.category ?? ''}
              {m.serves ? ` · one batch serves about ${m.serves}` : ''}
              {m.batches_needed ? ` · make ${m.batches_needed} batch(es)` : ''}
              {m.quantity_for_meals ? ` for ${m.quantity_for_meals} meals` : ''}
            </Text>
            {m.description ? <Text style={typography.small}>{m.description}</Text> : null}
            {m.recipe_notes ? <Text style={typography.small}>{m.recipe_notes}</Text> : null}
            {m.allergens ? <Text style={typography.small}>Allergens: {m.allergens}</Text> : null}
          </Card>))}
      {!isHost && isVolunteer ? (
        p.my_join_status
          ? <Chip label={`Your join request: ${p.my_join_status}`} selected />
          : (
            <Button title="Request to join this party" loading={busy}
              onPress={() => void act(async () => {
                const result = await api.requestToJoinParty(partyId);
                return result.detail
                  ?? 'Request sent. The host accepts first; their address is shared only after they accept.';
              })} />
          )
      ) : null}
      {isHost || isSupervisor || isCoordinator ? (
        <>
          <Text style={typography.heading}>Join requests</Text>
          {joinRequests.length === 0
            ? <EmptyState title="No join requests yet" />
            : joinRequests.map((j) => (
              <Card key={String(j.id)}>
                <Text style={typography.body}>{j.family?.name ?? 'Family'}</Text>
                <Text style={typography.small}>
                  {j.guest_count ? `${j.guest_count} guest(s) · ` : ''}{j.status}
                </Text>
                {j.message ? <Text style={typography.small}>“{j.message}”</Text> : null}
                {j.status === 'pending' && isHost ? (
                  <>
                    <Button title="Accept (shares your address)" loading={busy}
                      onPress={() => void act(async () => {
                        const r = await api.acceptJoinRequest(j.id);
                        return r.detail ?? 'Accepted.';
                      })} />
                    <Button title="Decline" variant="danger" disabled={busy}
                      onPress={() => void act(async () => {
                        const r = await api.declineJoinRequest(j.id);
                        return r.detail ?? 'Declined.';
                      })} />
                  </>
                ) : null}
              </Card>))}
          <Card>
            <Text style={typography.heading}>Phone-only host link</Text>
            <Text style={typography.small}>
              A host without an account manages this party from a secure
              WhatsApp link — no app or signup needed. Mint a fresh link
              to share with the host family.
            </Text>
            <Button title="Create host action link" variant="secondary"
              loading={busy}
              onPress={() => void act(async () => {
                const link = await api.createPartyActionLink(partyId);
                if (link.url) {
                  await Share.share({
                    message: `Your cooking party link (no account needed): ${link.url}`,
                  });
                  return 'Link created and shared. It expires after the service date and can be revoked.';
                }
                return 'Link created, but the server did not return a URL.';
              })} />
          </Card>
        </>
      ) : null}
      <Button title="Upload party photos" variant="secondary"
        onPress={() => navigation.navigate('PhotoUpload',
          { partyId, shiftId: p.shift ?? undefined })} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}

/** Photo upload from device (consent required, server-enforced). */
export function PhotoUploadScreen(
  { route }: { route: { params?: { partyId?: Id; shiftId?: Id } } },
) {
  const { partyId, shiftId } = route.params ?? {};
  const [asset, setAsset] = useState<ImagePicker.ImagePickerAsset | undefined>();
  const [caption, setCaption] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const photos = useAsync(
    () => (partyId ? api.photos({ party: partyId }) : Promise.resolve([])),
    [partyId]);

  const pick = async () => {
    setError(undefined);
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      setError('Photo library permission is needed to pick a picture.');
      return;
    }
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.85,
    });
    if (!result.canceled && result.assets?.[0]) setAsset(result.assets[0]);
  };
  const upload = async () => {
    if (!asset) { setError('Pick a picture first.'); return; }
    if (!consent) {
      setError('Confirm everyone pictured consented to sharing.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const form = new FormData();
      const name = asset.fileName ?? `photo-${Date.now()}.jpg`;
      // Web: image-picker assets carry a real File; the RN
      // {uri,name,type} shape only works on native.
      const webFile = (asset as { file?: Blob }).file;
      if (webFile) {
        form.append('image', webFile, name);
      } else if (asset.uri.startsWith('blob:') || asset.uri.startsWith('data:')) {
        form.append('image', await (await fetch(asset.uri)).blob(), name);
      } else {
        form.append('image', {
          uri: asset.uri, name, type: asset.mimeType ?? 'image/jpeg',
        } as unknown as Blob);
      }
      if (partyId) form.append('party', String(partyId));
      if (shiftId) form.append('shift', String(shiftId));
      if (caption.trim()) form.append('caption', caption.trim());
      form.append('consent_confirmed', 'true');
      await api.uploadPhoto(form);
      setNotice('Photo uploaded. Thank you for serving.');
      setAsset(undefined); setCaption(''); setConsent(false);
      await photos.reload();
    } catch (e) { setError(errText(e, 'Upload failed. The photo was not saved.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Upload photos</Text>
      <Text style={typography.body}>
        Party and delivery photos help recognition posts. Only upload
        pictures where everyone pictured consented.
      </Text>
      <Button title={asset ? 'Pick a different picture' : 'Pick a picture'}
        variant="secondary" onPress={pick} />
      {asset ? (
        <Image source={{ uri: asset.uri }}
          style={{ width: '100%', height: 240, borderRadius: 14 }}
          resizeMode="cover" accessibilityLabel="Selected photo preview" />
      ) : null}
      <TextField label="Caption (optional)" value={caption}
        onChangeText={setCaption} />
      <ToggleRow label="Everyone pictured consented to sharing"
        value={consent} onChange={setConsent}
        description="Required. Minors are never shown publicly without consent." />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Upload photo" onPress={upload} loading={busy} />
      {partyId ? (
        <>
          <Text style={typography.heading}>Party photos</Text>
          {photos.loading ? <Loading />
            : photos.error ? <ErrorState message={photos.error} onRetry={photos.reload} />
            : (photos.data ?? []).length === 0
              ? <EmptyState title="No photos yet" />
              : (photos.data ?? []).map((photo) => (
                <Card key={String(photo.id)}>
                  {photo.image || photo.image_url ? (
                    <Image source={{ uri: photo.image ?? photo.image_url }}
                      style={{ width: '100%', height: 200, borderRadius: 12 }}
                      resizeMode="cover" />
                  ) : null}
                  {photo.caption
                    ? <Text style={typography.small}>{photo.caption}</Text> : null}
                </Card>))}
        </>
      ) : null}
    </Screen>
  );
}

/**
 * Claimed-volunteer self-service: full history across programs,
 * grouped per program (GET /me/history/).
 */
export function MyHistoryScreen() {
  const history = useAsync(() => api.myHistory());
  const data = history.data;
  const totals = data?.totals;
  const offerCard = (o: Offer) => (
    <Card key={String(o.id)}>
      <Text style={typography.body}>
        {formatDate(o.shift?.date)}
        {o.shift?.shelter?.name ? ` · ${o.shift.shelter.name}` : ''}
      </Text>
      <Text style={typography.small}>{o.role ?? ''} · {o.status ?? ''}</Text>
    </Card>
  );
  return (
    <Screen>
      <Text style={typography.title}>My service history</Text>
      <Text style={typography.body}>
        Your family&apos;s shifts, service records and award standing
        across every program you belong to, including service from
        before you claimed your phone-only volunteer record.
      </Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : !data || data.programs.length === 0
          ? <EmptyState title="No history yet"
              message="Join a program as a volunteer family and your shifts and service will appear here." />
          : (
            <>
              {totals ? (
                <Card>
                  <Text style={typography.heading}>All programs</Text>
                  <Text style={typography.body}>
                    {totals.upcoming} upcoming · {totals.past} past ·{' '}
                    {totals.service_records} service record(s) ·{' '}
                    {totals.meals_served} meals served ·{' '}
                    {totals.services_last_12m} service(s) in the last 12 months
                  </Text>
                </Card>
              ) : null}
              {data.programs.map((entry) => (
                <View key={entry.program.slug} style={{ gap: 12 }}>
                  <Text style={typography.heading}>
                    {entry.program.brand_name ?? entry.program.name}
                  </Text>
                  <Text style={typography.small}>
                    {entry.membership_status ? `Membership: ${entry.membership_status}` : 'History only'}
                    {entry.joined_via ? ` · joined via ${entry.joined_via}` : ''}
                    {entry.award?.tier
                      ? ` · ${entry.award.tier} (${entry.award.services_last_12m ?? 0} service(s) in 12 months)`
                      : ''}
                  </Text>
                  <Text style={typography.body}>Upcoming</Text>
                  {entry.upcoming_shifts.length === 0
                    ? <Text style={typography.small}>No upcoming shifts.</Text>
                    : entry.upcoming_shifts.map(offerCard)}
                  <Text style={typography.body}>Past</Text>
                  {entry.past_shifts.length === 0
                    ? <Text style={typography.small}>No past shifts.</Text>
                    : entry.past_shifts.map(offerCard)}
                  {entry.service_records.length ? (
                    <>
                      <Text style={typography.body}>Service records</Text>
                      {entry.service_records.map((r) => (
                        <Card key={String(r.id)}>
                          <Text style={typography.body}>
                            {formatDate(r.service_date)}
                            {r.kind ? ` · ${r.kind}` : ''}
                            {r.meals_served ? ` · ${r.meals_served} meals` : ''}
                          </Text>
                        </Card>))}
                    </>
                  ) : null}
                </View>
              ))}
            </>
          )}
    </Screen>
  );
}

/**
 * Phone-number change verified by WhatsApp OTP to the new number.
 * Old party action links are revoked server-side on change.
 * POST /me/phone-change/request|verify/ (code to the new number).
 */
export function PhoneChangeScreen() {
  const { user, refreshSession, currentProgram } = useAuth();
  const [newPhone, setNewPhone] = useState('');
  const [code, setCode] = useState('');
  const [codeSent, setCodeSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const request = async () => {
    if (!looksLikePhone(newPhone)) {
      setError('Enter the new mobile number with country code.');
      return;
    }
    if (newPhone.trim() === user?.phone) {
      setError('That is already your number.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.requestPhoneChange(newPhone.trim(), currentProgram?.slug);
      setCodeSent(true);
      setNotice(result.detail
        ?? `A WhatsApp code was sent to ${newPhone.trim()}. Enter it to confirm the change.`);
    } catch (e) { setError(errText(e, 'Could not send the code.')); }
    finally { setBusy(false); }
  };
  const verify = async () => {
    if (code.trim().length < 4) { setError('Enter the code from WhatsApp.'); return; }
    const ok = await confirmAction('Change your phone number?',
      'Your login and volunteer record move to the new number. Old party action links are revoked, and future codes go to the new number.',
      'Change number');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.verifyPhoneChange(code.trim(), currentProgram?.slug);
      await refreshSession();
      setNotice((result.detail ?? 'Phone number changed.')
        + (result.revoked_action_links
          ? ` ${result.revoked_action_links} old party link(s) revoked.` : '')
        + ' Sign in with the new number next time.');
      setCodeSent(false); setCode(''); setNewPhone('');
    } catch (e) { setError(errText(e, 'That code did not work. Number unchanged.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Change phone number</Text>
      <Text style={typography.body}>
        Current number: {user?.phone ?? '—'}. We verify the new number
        with a WhatsApp code before moving your account and volunteer
        record. Old secure party links are revoked when the number changes.
      </Text>
      <TextField label="New mobile number (WhatsApp)" value={newPhone}
        onChangeText={setNewPhone} keyboardType="phone-pad"
        placeholder="+1 425 555 0123" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={codeSent ? 'Resend code to new number' : 'Send code to new number'}
        variant="secondary" onPress={request} loading={busy} />
      {codeSent ? (
        <>
          <TextField label="One-time code" value={code} onChangeText={setCode}
            keyboardType="number-pad" autoComplete="one-time-code"
            placeholder="123456" />
          <Button title="Verify and change number" onPress={verify} loading={busy} />
        </>
      ) : null}
    </Screen>
  );
}

/**
 * Family profile self-service (claimed volunteers included): family
 * fields, members with FB/IG IDs, and per-member consents.
 */
export function FamilyProfileScreen() {
  const navigation = useNav();
  const { currentProgram, refreshSession, user } = useAuth();
  const family = useAsync(() => api.myFamily());
  const [form, setForm] = useState({
    name: '', city: '', area: '', contact_email: '', home_address: '',
  });
  const [memberEdits, setMemberEdits] = useState<Record<string, {
    facebook_id: string; instagram_id: string; whatsapp_id: string;
  }>>({});
  const [consentMemberId, setConsentMemberId] = useState<Id | undefined>();
  const [consent, setConsent] = useState({
    contact_sharing: false, social_tagging: false, photo: false, birthday: false,
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [ownDetails, setOwnDetails] = useState({
    date_of_birth: '', facebook_id: '', instagram_id: '',
  });

  useEffect(() => {
    const f = family.data;
    if (f) {
      setForm({
        name: f.name ?? '', city: f.city ?? '', area: f.area ?? '',
        contact_email: f.contact_email ?? '', home_address: f.home_address ?? '',
      });
      const edits: typeof memberEdits = {};
      for (const m of f.members ?? []) {
        if (m.id) {
          edits[String(m.id)] = {
            facebook_id: m.facebook_id ?? '',
            instagram_id: m.instagram_id ?? '',
            whatsapp_id: m.whatsapp_id ?? '',
          };
        }
      }
      setMemberEdits(edits);
      const digits = (v?: string) => (v ?? '').replace(/\D/g, '');
      const own = (f.members ?? []).find(
        (m) => m.phone && digits(m.phone) === digits(user?.phone));
      if (own) {
        setOwnDetails({
          date_of_birth: own.date_of_birth ?? '',
          facebook_id: own.facebook_id ?? '',
          instagram_id: own.instagram_id ?? '',
        });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [family.data]);

  const members = family.data?.members ?? [];
  const consentMember = members.find((m) => String(m.id) === String(consentMemberId))
    ?? members.find((m) => m.is_primary) ?? members[0];

  useEffect(() => {
    if (consentMember) {
      const next = {
        contact_sharing: false, social_tagging: false, photo: false, birthday: false,
      };
      for (const c of consentMember.consents ?? []) {
        if (c.kind in next) next[c.kind as keyof typeof next] = c.granted;
      }
      setConsent(next);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [consentMember?.id, family.data]);

  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await family.reload(); await refreshSession(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  if (family.loading) return <Screen><Loading /></Screen>;
  if (family.error || !family.data) {
    return (
      <Screen>
        <Text style={typography.title}>Family profile</Text>
        <EmptyState title="No family profile yet"
          message="A family profile is only needed to volunteer. Supervisors and coordinators do not need one." />
        <TextField label="Family name" value={form.name}
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))}
          placeholder="e.g. Sharma family" />
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        <Button title="Register family" loading={busy}
          onPress={() => void act(async () => {
            if (!form.name.trim()) throw new Error('Enter your family name.');
            await api.createFamily({
              name: form.name.trim(), program_slug: currentProgram?.slug,
            });
            return 'Family registered.';
          })} />
      </Screen>
    );
  }

  return (
    <Screen>
      <Text style={typography.title}>Family profile</Text>
      <Card>
        <Text style={typography.heading}>Family</Text>
        <TextField label="Family name" value={form.name}
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))} />
        <TextField label="City" value={form.city}
          onChangeText={(v) => setForm((f) => ({ ...f, city: v }))} />
        <TextField label="Area" value={form.area}
          onChangeText={(v) => setForm((f) => ({ ...f, area: v }))} />
        <TextField label="Contact email" value={form.contact_email}
          onChangeText={(v) => setForm((f) => ({ ...f, contact_email: v }))}
          keyboardType="email-address" autoCapitalize="none" />
        <TextField label="Home address (hosting; shared only after you accept a join request)"
          value={form.home_address}
          onChangeText={(v) => setForm((f) => ({ ...f, home_address: v }))} />
        <Button title="Save family profile" loading={busy}
          onPress={() => void act(async () => {
            await api.updateMyFamily({
              name: form.name.trim(), city: form.city.trim(),
              area: form.area.trim(), contact_email: form.contact_email.trim(),
              home_address: form.home_address.trim(),
            });
            return 'Family profile saved.';
          })} />
      </Card>
      <Text style={typography.heading}>Members and social IDs</Text>
      {members.length === 0
        ? <EmptyState title="No members yet" message="Add members so everyone gets recognised." />
        : members.map((m) => {
          const edit = memberEdits[String(m.id)] ?? {
            facebook_id: '', instagram_id: '', whatsapp_id: '',
          };
          const setEdit = (patch: Partial<typeof edit>) => setMemberEdits(
            (all) => ({ ...all, [String(m.id)]: { ...edit, ...patch } }));
          return (
            <Card key={String(m.id)}>
              <Text style={typography.body}>
                {m.name}{m.is_primary ? ' · primary' : ''}
                {m.is_minor ? ' · minor (protected)' : ''}
              </Text>
              {m.phone ? <Text style={typography.small}>{m.phone}</Text> : null}
              {m.date_of_birth ? (
                <Text style={typography.small}>
                  Date of birth: {m.date_of_birth}
                  {m.date_of_birth_verified ? ' · confirmed' : ' · unverified'}
                </Text>
              ) : null}
              {(m.facebook_id && !m.facebook_id_verified)
                || (m.instagram_id && !m.instagram_id_verified) ? (
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                  {m.facebook_id && !m.facebook_id_verified
                    ? <Chip label="Facebook ID unverified" /> : null}
                  {m.instagram_id && !m.instagram_id_verified
                    ? <Chip label="Instagram ID unverified" /> : null}
                </View>
              ) : null}
              {(!m.date_of_birth_verified && m.date_of_birth)
                || (m.facebook_id && !m.facebook_id_verified)
                || (m.instagram_id && !m.instagram_id_verified) ? (
                <Text style={typography.small}>
                  Unverified details are not used for recognition tagging
                  or birthday wishes until the person confirms their own
                  details.
                </Text>
              ) : null}
              <TextField label="Facebook ID (optional)" value={edit.facebook_id}
                onChangeText={(v) => setEdit({ facebook_id: v })}
                autoCapitalize="none" />
              <TextField label="Instagram ID (optional)" value={edit.instagram_id}
                onChangeText={(v) => setEdit({ instagram_id: v })}
                autoCapitalize="none" />
              <TextField label="WhatsApp ID (optional)" value={edit.whatsapp_id}
                onChangeText={(v) => setEdit({ whatsapp_id: v })}
                autoCapitalize="none" />
              <Button title={`Save ${m.name}'s IDs`} variant="secondary"
                loading={busy}
                onPress={() => m.id && void act(async () => {
                  await api.updateMember(m.id!, edit);
                  return `${m.name}'s social IDs saved.`;
                })} />
            </Card>
          );
        })}
      {(() => {
        const digits = (v?: string) => (v ?? '').replace(/\D/g, '');
        const ownMember = members.find(
          (m) => m.phone && digits(m.phone) === digits(user?.phone));
        if (!ownMember?.id) {
          return (
            <Card>
              <Text style={typography.heading}>Confirm your own details</Text>
              <Text style={typography.small}>
                No family member matches your signed-in phone
                {user?.phone ? ` (${user.phone})` : ''}, so there is
                nothing to confirm here. Details a supervisor supplied
                stay unverified until the person themselves confirms
                them after claiming their record by signing in with
                their phone.
              </Text>
            </Card>
          );
        }
        const fields = [
          ['date_of_birth', 'Date of birth (YYYY-MM-DD)',
            ownMember.date_of_birth_verified],
          ['facebook_id', 'Facebook ID', ownMember.facebook_id_verified],
          ['instagram_id', 'Instagram ID', ownMember.instagram_id_verified],
        ] as const;
        const unverified = fields.filter(
          ([key, , verified]) => ownDetails[key].trim() && !verified);
        return (
          <Card>
            <Text style={typography.heading}>Confirm your own details</Text>
            <Text style={typography.small}>
              For {ownMember.name}. A supervisor may have supplied
              these when adding you; they stay unverified — no
              recognition tagging, no birthday wish — until you
              confirm them yourself. Only you can confirm your own
              details. Correct anything wrong, then confirm.
            </Text>
            {fields.map(([key, label, verified]) => (
              <View key={key} style={{ gap: 4 }}>
                <TextField label={label} value={ownDetails[key]}
                  onChangeText={(v) => setOwnDetails(
                    (d) => ({ ...d, [key]: v }))}
                  autoCapitalize="none"
                  placeholder={key === 'date_of_birth' ? '1990-01-31' : undefined} />
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  {ownDetails[key].trim()
                    ? <Chip label={verified ? 'Confirmed' : 'Unverified'}
                        selected={!verified} />
                    : <Chip label="Not set" />}
                </View>
              </View>
            ))}
            <Button
              title={unverified.length
                ? 'These are my details — confirm them'
                : 'Save and confirm my details'}
              loading={busy}
              onPress={() => void act(async () => {
                const values = {
                  ...(ownDetails.date_of_birth.trim()
                    ? { date_of_birth: ownDetails.date_of_birth.trim() } : {}),
                  ...(ownDetails.facebook_id.trim()
                    ? { facebook_id: ownDetails.facebook_id.trim() } : {}),
                  ...(ownDetails.instagram_id.trim()
                    ? { instagram_id: ownDetails.instagram_id.trim() } : {}),
                };
                if (!Object.keys(values).length) {
                  throw new Error('Enter at least one detail to confirm.');
                }
                const result = await api.confirmMyDetails(ownMember.id!, {
                  confirm: Object.keys(values) as (
                    'date_of_birth' | 'facebook_id' | 'instagram_id')[],
                  ...values,
                });
                const confirmed = result.confirmed_fields ?? [];
                if (!confirmed.length) {
                  throw new Error(
                    'The server did not confirm any field. Check the '
                    + 'values and try again.');
                }
                return `Confirmed: ${confirmed
                  .map((f) => f.replace(/_/g, ' ')).join(', ')}.`;
              })} />
          </Card>
        );
      })()}
      <Button title="Add / finish family members" variant="secondary"
        onPress={() => navigation.navigate('AddMembers')} />
      {consentMember?.id ? (
        <Card>
          <Text style={typography.heading}>Privacy choices</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {members.filter((m) => m.id).map((m) => (
              <Chip key={String(m.id)} label={m.name}
                selected={String(consentMember.id) === String(m.id)}
                onPress={() => setConsentMemberId(m.id)} />
            ))}
          </View>
          <Text style={typography.small}>
            For {consentMember.name}. All sharing is off by default;
            minors are never shown publicly.
          </Text>
          <ToggleRow label="Share phone with shift team"
            value={consent.contact_sharing}
            onChange={(v) => setConsent((c) => ({ ...c, contact_sharing: v }))} />
          <ToggleRow label="Tag in recognition posts (FB/IG)"
            value={consent.social_tagging}
            onChange={(v) => setConsent((c) => ({ ...c, social_tagging: v }))} />
          <ToggleRow label="Use photo in thank-you posts" value={consent.photo}
            onChange={(v) => setConsent((c) => ({ ...c, photo: v }))} />
          <ToggleRow label="Birthday wishes (month/day only)"
            value={consent.birthday}
            onChange={(v) => setConsent((c) => ({ ...c, birthday: v }))} />
          <Button title="Save privacy choices" loading={busy}
            onPress={() => void act(async () => {
              await api.updateMemberConsents(consentMember.id!, consent);
              return 'Privacy choices saved.';
            })} />
        </Card>
      ) : null}
      <Button title="Join another program" variant="secondary"
        onPress={() => navigation.navigate('JoinProgram')} />
      <Button title="My service history" variant="secondary"
        onPress={() => navigation.navigate('MyHistory')} />
      <Button title="Change phone number" variant="secondary"
        onPress={() => navigation.navigate('PhoneChange')} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}
