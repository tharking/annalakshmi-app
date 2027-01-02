import { MemberAgeQuestion } from './MemberAgeQuestion';
import React, { useEffect, useState } from 'react';
import { HoursSummaryCard, SignupAttendanceCard } from './VolunteerHoursScreen';
import { Image, Platform, Pressable, Text, View } from 'react-native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';
import { api } from '../api/client';
import type {
  HostSubmitPrefill, Id, Offer, Shift, ShiftRole,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, Screen, TextField, TextLink, ToggleRow,
} from '../components/ui';
import { FamilyAvatar } from '../components/ProfilePicture';
import { ShelterLink } from '../components/EntityLinks';
import { HistorySignupCard } from '../components/HistorySignupCard';
import {
  AutoSchedulingStatusCard, lastSuccessfulCookingPartyDate,
  mappedShelterNamesOf,
} from '../components/guardrails';
import { NearbyShelterPicker } from '../components/NearbyShelterPicker';
import {
  mappedNamesFromResponse, nearbyMappingNote, nearbyShelters,
} from '../utils/nearbyShelters';
import {
  FindYourFamilyCard, IncomingFamilyJoinCard,
} from '../components/FamilyJoin';
import { FamilyInviteShareCard } from './OnboardingWizardScreens';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO, looksLikePhone } from '../utils/format';
import {
  joinedViaLabel, statusLabel as plainStatusLabel, tierLabel,
} from '../utils/labels';
import {
  displayName, isPlaceholderFamilyName, isPlaceholderPersonName,
} from '../utils/displayName';
import {
  groupOffers, HOW_SERVICE_IS_COUNTED, mergePastHistory,
} from '../utils/historyGroups';
import { absoluteSignupUrl } from '../utils/signupLink';
import { openSignup } from '../utils/openSignup';
import {
  ensureCameraPermission, ensurePhotoPermission, isPermissionError,
  openAppSettings, PERMISSION_DENIED, PERMISSION_RATIONALE,
  type PermissionKind,
} from '../utils/permissions';
import { setDiagnosticsOptedOut } from '../utils/telemetry';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);
const ROLE_LABEL: Record<ShiftRole, string> = {
  cook: 'Host', contributor: 'Contributor', delivery: 'Deliver', cook_delivery: 'Host and deliver',
};
const roleLabel = (role?: string | null) => (
  role && role in ROLE_LABEL ? ROLE_LABEL[role as ShiftRole] : '');
const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
/** Volunteer shelters: join or leave shelters; selecting a
 * nearby shelter also maps shelters within 10 miles. */
export function MySheltersScreen() {
  const navigation = useNav();
  const { currentProgram, isVolunteer, hasFamily } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const mappings = useAsync(
    () => (slug ? api.myShelterMappings(slug) : Promise.resolve([])), [slug]);
  const history = useAsync(
    () => (isVolunteer ? api.myHistory(slug) : Promise.resolve(undefined)),
    [slug, isVolunteer]);
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [pickedId, setPickedId] = useState<Id | undefined>();
  const [zip, setZip] = useState<string | undefined>();
  const [zipBusy, setZipBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const byShelter = new Map(
    (mappings.data ?? []).map((m) => [String(m.shelter_id), m]));
  const joinedMappings = (mappings.data ?? [])
    .filter((m) => m.joined ?? m.is_active);
  const joinedCount = joinedMappings.length;
  const joinedNames = joinedMappings.map((m) => m.shelter_name);
  const picked = (shelters.data ?? []).find(
    (s) => String(s.id) === String(pickedId));
  const toggle = async (shelterId: Id, name: string, join: boolean) => {
    setBusyId(String(shelterId)); setError(undefined); setNotice(undefined);
    try {
      if (join) {
        const result = await api.joinShelter(shelterId);
        const shelter = (shelters.data ?? []).find(
          (s) => String(s.id) === String(shelterId));
        const fromResponse = mappedNamesFromResponse(
          result as unknown as Record<string, unknown>);
        const computed = shelter
          ? [shelter.name, ...nearbyShelters(
            shelter, shelters.data ?? [])
            .filter((s) => {
              const row = byShelter.get(String(s.id));
              return !row || (row.joined ?? row.is_active);
            })
            .map((s) => s.name)]
          : [name];
        const mapped = [...new Set([
          ...joinedNames,
          ...(fromResponse.length ? fromResponse : computed),
        ])];
        await mappings.reload();
        await family.reload();
        setNotice(`Your family is mapped to ${mapped.join(', ')}. `
          + 'You can see and ask for open Signups there, and '
          + 'leave any one shelter below any time.');
      } else {
        const wasLast = joinedCount <= 1;
        await api.leaveShelter(shelterId);
        await mappings.reload();
        await family.reload();
        setNotice(wasLast
          ? `Left ${name}. That was your family's last shelter, `
            + 'so automatic Signup offers stop until you select '
            + 'a nearby shelter again. You can rejoin any time.'
          : `Left ${name}. Your family stays mapped to its `
            + 'other shelters. You can rejoin any time.');
      }
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };
  const confirmJoin = async (shelterId: Id, name: string) => {
    const shelter = (shelters.data ?? []).find(
      (s) => String(s.id) === String(shelterId));
    const ok = await confirmAction(`Join ${name}?`,
      nearbyMappingNote(shelter, shelters.data ?? []),
      'Join shelter');
    if (ok) void toggle(shelterId, name, true);
  };

  return (
    <Screen>
      <Text style={typography.title}>My shelters</Text>
      <Text style={typography.body}>
        Select a nearby shelter your family wants to serve at with{' '}
        {currentProgram?.brand_name ?? currentProgram?.name ?? 'Annalakshmi'}.
        Your family will also be mapped to other nearby shelters
        within 10 miles. You can leave any one shelter any time.
      </Text>
      {isVolunteer ? (
        <Card>
          <Text style={typography.heading}>Shelters we serve</Text>
          {joinedCount ? (
            <Text style={typography.body}>
              {joinedNames.join(', ')}
            </Text>
          ) : null}
          {(shelters.data ?? []).length ? (<>
            <NearbyShelterPicker shelters={shelters.data ?? []}
              selectedId={pickedId}
              onSelect={(s) => { setPickedId(s.id);
                setError(undefined); }} />
            <Button
              title={picked
                ? `Join ${picked.name} and nearby shelters`
                : 'Join nearby shelters'}
              disabled={!picked}
              loading={picked
                ? busyId === String(picked.id) : false}
              onPress={() => picked
                && void confirmJoin(picked.id, picked.name)} />
          </>) : null}
          <Text style={typography.body}>
            Invites only come for shelters your family is mapped
            to. Mapped to none? Add your home ZIP, and invites
            come for the shelter closest to you and other shelters
            within 10 miles of it. Your ZIP is never shown to
            other volunteers.
          </Text>
          <TextField label="Home ZIP code (optional)"
            value={zip ?? family.data?.home_zip ?? ''}
            onChangeText={(v) => setZip(v.replace(/[^0-9]/g, '').slice(0, 5))}
            keyboardType="number-pad" maxLength={5}
            placeholder="98012" />
          <Button title="Save ZIP" variant="secondary" loading={zipBusy}
            onPress={async () => {
              setZipBusy(true); setError(undefined);
              try {
                await api.updateMyFamily({
                  home_zip: (zip ?? family.data?.home_zip ?? '').trim(),
                });
                await family.reload();
                setNotice('ZIP saved. The closest shelter and '
                  + 'shelters within 10 miles of it are used only '
                  + 'when your family is mapped to no shelters.');
              } catch (e) { setError(errText(e, 'ZIP did not save.')); }
              finally { setZipBusy(false); }
            }} />
        </Card>
      ) : null}
      {isVolunteer && !mappings.loading ? (
        <AutoSchedulingStatusCard
          info={family.data?.auto_scheduling}
          mappedShelterNames={mappedShelterNamesOf(family.data,
            family.data?.auto_scheduling)}
          joinedShelterNames={joinedNames}
          lastCookingPartyDate={lastSuccessfulCookingPartyDate({
            serviceRecords: (history.data?.programs ?? [])
              .flatMap((entry) => entry.service_records),
            pastOffers: (history.data?.programs ?? [])
              .flatMap((entry) => entry.past_shifts),
          })}
          programSlug={slug}
          onChanged={async () => {
            await family.reload(); await mappings.reload();
          }} />
      ) : null}
      {!isVolunteer ? (
        <Card>
          <Text style={typography.heading}>Register your family first</Text>
          <Text style={typography.body}>
            A volunteer family joins shelters here. Registering
            takes a minute, then come back here to select a
            nearby shelter.
          </Text>
          <Button title={hasFamily ? 'Join Annalakshmi' : 'Register your family'}
            onPress={() => navigation.navigate('JoinProgram')} />
        </Card>
      ) : joinedCount > 0 ? (
        <Button title={`See Signups at my ${joinedCount === 1 ? 'shelter' : `${joinedCount} shelters`}`}
          onPress={() => navigation.navigate('Tabs',
            { screen: 'Shifts', params: { filter: 'open',
              shelterId: joinedMappings[0]
                ? String(joinedMappings[0].shelter_id) : undefined,
              resetAt: Date.now() } })} />
      ) : (
        <Notice message="Your family is not mapped to a shelter yet. Select a nearby shelter above, or pick an open Signup yourself." />
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {shelters.loading || mappings.loading ? <Loading />
        : shelters.error ? <ErrorState message={shelters.error} onRetry={shelters.reload} />
        : mappings.error ? <ErrorState message={mappings.error} onRetry={mappings.reload} />
        : (shelters.data ?? []).length === 0
          ? <EmptyState title="No shelters yet"
              message="Shelters appear here once an organizer adds them. Meanwhile, see open Signups."
              actionTitle="See Signups"
              onAction={() => navigation.navigate('Tabs',
                { screen: 'Shifts', params: { filter: 'open', resetAt: Date.now() } })} />
          : (shelters.data ?? []).map((s) => {
            const mapping = byShelter.get(String(s.id));
            const isJoined = Boolean(mapping?.joined ?? mapping?.is_active);
            return (
              <Card key={String(s.id)}>
                <ShelterLink shelterId={s.id} name={s.name}
                  textStyle={typography.heading}
                  subtitle={[s.city, s.area].filter(Boolean).join(' · ')
                    + (s.meals_needed
                      ? ` · ${s.meals_needed} meals` : '')} />
                {isJoined ? <Chip label="Joined" selected /> : null}
                {isJoined ? (
                  <Button title={`See Signups at ${s.name}`} variant="ghost"
                    onPress={() => navigation.navigate('Tabs',
                      { screen: 'Shifts', params: { filter: 'open',
                        shelterId: String(s.id), resetAt: Date.now() } })} />
                ) : null}
                <Button
                  title={isJoined ? `Leave ${s.name}` : `Join ${s.name}`}
                  variant={isJoined ? 'danger' : 'secondary'}
                  disabled={!isVolunteer}
                  loading={busyId === String(s.id)}
                  onPress={async () => {
                    if (isJoined) {
                      const ok = await confirmAction(`Leave ${s.name}?`,
                        joinedCount <= 1
                          ? 'This is your family\'s last shelter. '
                            + 'Automatic Signup offers will stop '
                            + 'until you select a nearby shelter '
                            + 'again. You can rejoin any time.'
                          : 'Your family will no longer be mapped '
                            + 'to this shelter. It stays mapped to '
                            + 'its other shelters, and you can '
                            + 'rejoin any time.',
                        'Leave shelter');
                      if (!ok) return;
                      void toggle(s.id, s.name, false);
                    } else {
                      void confirmJoin(s.id, s.name);
                    }
                  }} />
              </Card>
            );
          })}
    </Screen>
  );
}

/** Photo upload from device (consent required, server-enforced).
 * For one Signup it also shows that Signup's thank-you checklist
 * (pics, who attended, meal, meals, family name) from the Signup
 * and its host-submit prefill, so the host can see what is still
 * missing before heading back to Signups to confirm. */
export function PhotoUploadScreen(
  { route }: { route: { params?: { shiftId?: Id;
    returnToPost?: boolean } } },
) {
  const navigation = useNav();
  const { shiftId, returnToPost } = route.params ?? {};
  const [assets, setAssets] = useState<ImagePicker.ImagePickerAsset[]>([]);
  const [caption, setCaption] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [justUploaded, setJustUploaded] = useState(false);
  const [deniedKind, setDeniedKind] = useState<PermissionKind | undefined>();
  const photos = useAsync(
    () => (shiftId ? api.photos({ shift: shiftId })
      : Promise.resolve([])), [shiftId]);
  // Checklist sources: the Signup itself plus the host-submit
  // prefill (who attended incl. contributors, meal, meals,
  // family name). Either may fail on its own; the other still
  // fills what it can, and uploading never waits on them.
  const sunday = useAsync(async (): Promise<{
    shift?: Shift; prefill?: HostSubmitPrefill;
  }> => {
    if (!shiftId) return {};
    const [shift, prefill] = await Promise.all([
      api.shift(shiftId).catch(() => undefined),
      api.hostSubmitPrefill(shiftId).catch(() => undefined),
    ]);
    return { shift, prefill };
  }, [shiftId]);

  const shift = sunday.data?.shift;
  const prefill = sunday.data?.prefill;
  // Consented count only (#77): an unconsented upload does not
  // satisfy the pics step. This session's uploads are consented
  // at upload time, so they count too.
  const photoCount = Math.max(
    photos.data?.length ?? 0,
    shift?.consented_photo_count ?? 0,
    prefill?.consented_photo_count ?? 0,
  );
  const attendees = prefill?.attendees?.trim()
    || (prefill?.attendee_names ?? []).join(', ')
    || shift?.host_attendees?.trim() || '';
  const meal = prefill?.meal?.trim()
    || shift?.host_meal?.trim()
    || (prefill?.menu_names ?? shift?.menu_names ?? []).join(', ');
  const mealsCount = prefill?.meals_count
    ?? shift?.host_meals_count
    ?? shift?.total_meals
    ?? shift?.meals_needed
    ?? null;
  const familyName = prefill?.family_name?.trim()
    || shift?.cook_family?.name?.trim() || '';
  const familyNameReady = Boolean(familyName)
    && !prefill?.needs_family_name
    && !isPlaceholderFamilyName(familyName);
  const checklist = shiftId ? [
    {
      key: 'pics', done: photoCount > 0,
      label: photoCount > 0
        ? `Pics shared (${photoCount}, with consent)` : 'Pics — add at least one below',
    },
    {
      key: 'attendees', done: Boolean(attendees),
      label: attendees
        ? `Who attended: ${attendees}`
        : 'Who attended — still needed',
    },
    {
      key: 'meal', done: Boolean(meal),
      label: meal ? `Meal: ${meal}` : 'Meal prepared — still needed',
    },
    {
      key: 'meals', done: Boolean(mealsCount),
      label: mealsCount
        ? `Meals: ${mealsCount}` : 'Number of meals — still needed',
    },
    {
      key: 'family', done: familyNameReady,
      label: familyNameReady
        ? `Family name for the thank-you post: ${displayName(familyName)}`
        : 'Real family name — still needed for the thank-you post',
    },
  ] : [];
  const missing = checklist.filter((item) => !item.done);
  // Done here returns to the Signup detail below this action
  // page (or the thank-you editor, when pics were added from
  // there); only a stack with nothing below pushes the detail.
  const goToMine = () => navigation.canGoBack()
    ? navigation.goBack()
    : shiftId
    ? openSignup(navigation, shiftId)
    : navigation.navigate('Tabs',
      { screen: 'Shifts', params: { filter: 'mine', resetAt: Date.now() } });

  const addAssets = (picked: ImagePicker.ImagePickerAsset[]) => {
    setAssets((current) => [...current, ...picked].slice(0, 8));
  };
  // Just-in-time: nothing is asked until a tap below. The system
  // photo picker on current iOS/Android needs no broad library
  // permission, so pick first; only an older OS that refuses gets
  // the permission request, then Settings recovery if final.
  const pick = async () => {
    setError(undefined); setDeniedKind(undefined);
    try {
      const result = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'], quality: 0.85,
        allowsMultipleSelection: true, selectionLimit: 8,
      });
      if (!result.canceled && result.assets?.length) {
        addAssets(result.assets);
      }
    } catch (e) {
      if (!isPermissionError(e)) {
        setError(errText(e, 'Could not open your pictures.'));
        return;
      }
      const step = await ensurePhotoPermission();
      if (step === 'granted') {
        const result = await ImagePicker.launchImageLibraryAsync({
          mediaTypes: ['images'], quality: 0.85,
          allowsMultipleSelection: true, selectionLimit: 8,
        });
        if (!result.canceled && result.assets?.length) {
          addAssets(result.assets);
        }
      } else {
        setDeniedKind('photos');
      }
    }
  };
  const takePhoto = async () => {
    setError(undefined); setDeniedKind(undefined);
    const step = await ensureCameraPermission();
    if (step !== 'granted') {
      setDeniedKind('camera');
      return;
    }
    try {
      const result = await ImagePicker.launchCameraAsync({
        mediaTypes: ['images'], quality: 0.85,
      });
      if (!result.canceled && result.assets?.length) {
        addAssets(result.assets);
      }
    } catch (e) {
      if (isPermissionError(e)) setDeniedKind('camera');
      else setError(errText(e, 'Could not open the camera.'));
    }
  };
  const upload = async () => {
    if (!assets.length) { setError('Pick pictures first.'); return; }
    if (!consent) {
      setError('Confirm everyone pictured consented to sharing.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    let done = 0;
    try {
      // One consent covers this whole set of photos.
      for (const asset of assets) {
        const form = new FormData();
        const name = asset.fileName ?? `photo-${Date.now()}-${done}.jpg`;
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
        if (shiftId) form.append('shift', String(shiftId));
        if (caption.trim()) form.append('caption', caption.trim());
        form.append('consent_confirmed', 'true');
        await api.uploadPhoto(form);
        done += 1;
      }
      setAssets([]); setCaption(''); setConsent(false);
      setJustUploaded(true);
      await Promise.all([photos.reload(), sunday.reload()]);
      setNotice(done === 1
        ? 'Photo uploaded. Thank you for serving.'
        : `${done} photos uploaded. Thank you for serving.`);
    } catch (e) {
      await Promise.all([photos.reload(), sunday.reload()]);
      setError(done
        ? `${done} of ${assets.length} photos uploaded. The rest did not save: ${errText(e, 'upload failed')}`
        : errText(e, 'Upload failed. No photo was saved.'));
    } finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Upload photos</Text>
      <Text style={typography.body}>
        {shift
          ? `${[shift.shelter?.name, ...(shift.linked_shifts ?? []).map((g) => g.name)].filter(Boolean).join(' + ')} · ${formatDate(shift.date)}. `
          : ''}
        Signup team and delivery photos help thank-you posts. 2 to
        4 good pics is plenty. Pick them all at once; one consent
        covers the set. Only upload pictures where everyone
        pictured agreed to sharing.
      </Text>
      {shiftId ? (
        <Card>
          <Text style={typography.heading}>This Signup&apos;s checklist</Text>
          {sunday.loading && !sunday.data ? <Loading /> : (<>
            {checklist.map((item) => (
              <Text key={item.key} style={typography.body}>
                {item.done ? '✓' : '○'} {item.label}
              </Text>
            ))}
            <Text style={typography.small}>
              {missing.length === 0
                ? 'Everything is here. Go back to this Signup and confirm it is ready for its thank-you post.'
                : 'Who attended, the meal, meals and family name are checked on this Signup.'}
            </Text>
          </>)}
        </Card>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {justUploaded ? (
        <Card>
          <Text style={typography.heading}>Next step</Text>
          <Text style={typography.body}>
            {returnToPost
              ? 'Back in the thank-you editor, the new pics join '
                + 'the post selection. Deselect any you do not '
                + 'want to post.'
              : shiftId
              ? missing.length === 0
                ? 'Pics and details are complete. Go back to this Signup and confirm it is ready for its thank-you post.'
                : `Still needed: ${missing.map((item) => item.label.replace(/ —.*$/, '').toLowerCase()).join(', ')}. Add ${missing.length === 1 ? 'it' : 'them'} on this Signup, then confirm ready for post.`
              : 'Your photo is saved.'}
          </Text>
          <Button title={returnToPost
              ? 'Back to thank-you post'
              : shiftId ? "Back to this Signup" : "Go to Signups — Mine"}
            onPress={goToMine} />
          <TextLink title="Upload another photo"
            onPress={() => setJustUploaded(false)} />
        </Card>
      ) : null}
      <Text style={typography.small}>
        {PERMISSION_RATIONALE.photos}
        {Platform.OS !== 'web' ? ` ${PERMISSION_RATIONALE.camera}` : ''}
      </Text>
      {deniedKind ? (
        <Card>
          <Text style={typography.body}>
            {PERMISSION_DENIED[deniedKind]}
          </Text>
          <Button title="Open phone settings" variant="secondary"
            onPress={() => void openAppSettings()} />
          <TextLink title="I allowed it — try again"
            onPress={() => void (deniedKind === 'camera'
              ? takePhoto() : pick())} />
        </Card>
      ) : null}
      {Platform.OS !== 'web' ? (
        <Button title="Take photo" variant="secondary"
          icon="camera-outline" onPress={() => void takePhoto()} />
      ) : null}
      <Button title={assets.length
          ? `Pick more pictures (${assets.length} picked)`
          : 'Pick pictures (2 to 4 is plenty)'}
        variant="secondary" icon="images-outline"
        onPress={() => void pick()} />
      {assets.length ? (
        <TextLink title="Clear picked pictures"
          onPress={() => setAssets([])} />
      ) : null}
      {assets.length ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {assets.map((a) => (
            <Image key={a.uri} source={{ uri: a.uri }}
              style={{ width: 96, height: 96, borderRadius: 12 }}
              resizeMode="cover" accessibilityLabel="Selected photo preview" />
          ))}
        </View>
      ) : null}
      <TextField label="Caption for this photo (optional)" value={caption}
        onChangeText={setCaption}
        hint="Shown with this photo only. The thank-you post caption is written separately from who attended, the meal and the number of meals."
        placeholder="e.g. Packing meals together" />
      <ToggleRow label="Everyone pictured consented to sharing"
        value={consent} onChange={setConsent}
        description="Required, once for this set of photos. Children under 18 are never shown publicly." />
      <Button title={assets.length > 1
          ? `Upload ${assets.length} photos` : 'Upload photo'}
        onPress={upload} loading={busy} />
      {shiftId ? (
        <>
          <Text style={typography.heading}>
            Photos for this Signup
          </Text>
          {photos.loading ? <Loading />
            : photos.error ? <ErrorState message={photos.error} onRetry={photos.reload} />
            : (photos.data ?? []).length === 0
              ? <EmptyState title="No photos yet"
                  message="Pick a picture above, confirm consent, then upload — pics go on the thank-you post." />
              : (photos.data ?? []).map((photo) => (
                <Card key={String(photo.id)}>
                  {photo.image || photo.image_url ? (
                    <Image source={{ uri: photo.image ?? photo.image_url }}
                      style={{ width: '100%', height: 200, borderRadius: 12 }}
                      resizeMode="cover" />
                  ) : null}
                  {photo.caption
                    ? <Text style={typography.small}>{photo.caption}</Text> : null}
                  {photo.can_delete ? (
                    <Button title="Delete this photo" variant="danger"
                      disabled={busy}
                      onPress={async () => {
                        const ok = await confirmAction(
                          'Delete this photo?',
                          'It will be removed from this Signup and its thank-you post. This cannot be undone.',
                          'Delete photo');
                        if (!ok) return;
                        setBusy(true); setError(undefined);
                        try {
                          await api.deletePhoto(photo.id);
                          await Promise.all([photos.reload(), sunday.reload()]);
                          setNotice('Photo deleted.');
                        } catch (e) {
                          setError(errText(e, 'Could not delete that photo.'));
                        } finally { setBusy(false); }
                      }} />
                  ) : null}
                </Card>))}
        </>
      ) : null}
      {shiftId ? <SignupAttendanceCard shiftId={shift?.primary_shift_id ?? shiftId} /> : null}
    </Screen>
  );
}

/**
 * Full service history, grouped by group (GET /me/history/).
 * Raw API values (status, joined-via, tier) go through labels.
 */
export function MyHistoryScreen() {
  const navigation = useNav();
  const history = useAsync(() => api.myHistory());
  const data = history.data;
  const totals = data?.totals;
  // Grouped Signups fold into one row: shelter names joined,
  // meals totalled once, linked shelters never listed twice.
  const offerCards = (offers: Offer[]) => groupOffers(offers).map((group) => (
    <HistorySignupCard key={group.key}
      title={`${formatDate(group.date)}${
        group.shelterNames.length
          ? ` · ${group.shelterNames.join(' + ')}` : ''}${
        group.totalMeals ? ` · ${group.totalMeals} meals` : ''}`}
      subtitle={group.roles.map((role) => roleLabel(role))
        .filter(Boolean).join(' · ') || undefined}
      shiftId={group.shiftId}
      row={group} />
  ));
  const membershipLabel = (status?: string | null) => (
    status === 'active' ? 'Serving here now'
      : status === 'inactive' ? 'Not serving here right now'
        : status ? plainStatusLabel(status) : 'Past service only');
  return (
    <Screen>
      <Text style={typography.title}>My service history</Text>
      <HoursSummaryCard />
      <Text style={typography.body}>
        Your family&apos;s Signups and thank-you level, including service
        from before you signed in with your phone number.
      </Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : !data || data.programs.length === 0
          ? <EmptyState title="No history yet"
              message="Serve a Signup and it will appear here with your thank-you level."
              actionTitle="See open Signups"
              onAction={() => navigation.navigate('Tabs',
                { screen: 'Shifts', params: { filter: 'open', resetAt: Date.now() } })} />
          : (
            <>
              {totals ? (
                <Card>
                  <Text style={typography.heading}>All together</Text>
                  <Text style={typography.body}>
                    {totals.upcoming} upcoming ·{' '}
                    {totals.service_records}{' '}
                    {plural(totals.service_records, 'Signup', 'Signups')} served ·{' '}
                    {totals.meals_served} meals credited ·{' '}
                    {totals.services_last_12m}{' '}
                    {plural(totals.services_last_12m, 'Signup', 'Signups')} in the last 12 months
                  </Text>
                  <Text style={typography.small}>
                    {HOW_SERVICE_IS_COUNTED}
                  </Text>
                </Card>
              ) : null}
              {data.programs.map((entry) => (
                <View key={entry.program.slug} style={{ gap: 12 }}>
                  <Text style={typography.heading}>
                    {entry.program.brand_name ?? entry.program.name}
                  </Text>
                  <Text style={typography.small}>
                    {membershipLabel(entry.membership_status)}
                    {joinedViaLabel(entry.joined_via, 'joined yourselves',
                      'matched when you signed in')
                      ? ` · ${joinedViaLabel(entry.joined_via,
                        'joined yourselves', 'matched when you signed in')}`
                      : ''}
                    {entry.award?.tier && entry.award.tier !== 'none'
                      ? ` · ${tierLabel(entry.award.tier)} thank-you level (${entry.award.services_last_12m ?? 0} ${plural(entry.award.services_last_12m ?? 0, 'Signup', 'Signups')} in 12 months)`
                      : ''}
                  </Text>
                  <Text style={typography.body}>
                    Upcoming — tap a Signup to open it
                  </Text>
                  {entry.upcoming_shifts.length === 0
                    ? <Text style={typography.small}>No upcoming Signups.</Text>
                    : offerCards(entry.upcoming_shifts)}
                  <Text style={typography.body}>Past</Text>
                  {(() => {
                    const merged = mergePastHistory(
                      entry.past_shifts, entry.service_records);
                    return (
                      <>
                        {merged.served.length === 0
                          ? <Text style={typography.small}>
                              No past Signups.
                            </Text>
                          : merged.served.map((row) => (
                            <HistorySignupCard key={row.key}
                              title={`${formatDate(row.date)}${
                                row.shelterNames.length
                                  ? ` · ${row.shelterNames.join(' + ')}`
                                  : ''} · ${row.label}${
                                row.mealsCredited
                                  ? ` · ${row.mealsCredited} meals credited`
                                  : ''}`}
                              subtitle={row.recordCount > 1
                                ? `${row.recordCount} shelters that day, meals combined.`
                                : undefined}
                              shiftId={row.shiftId}
                              row={row} />))}
                        {merged.declined.length ? (
                          <>
                            <Text style={typography.body}>
                              Declined or cancelled
                            </Text>
                            {merged.declined.map((group) => (
                              <HistorySignupCard key={group.key}
                                title={`${formatDate(group.date)}${
                                  group.shelterNames.length
                                    ? ` · ${group.shelterNames.join(' + ')}`
                                    : ''}`}
                                subtitle={group.roles
                                  .map((role) => roleLabel(role))
                                  .filter(Boolean).join(' · ')
                                  || undefined}
                                shiftId={group.shiftId}
                                row={{
                                  ...group,
                                  // A declined/expired invite keeps
                                  // its own label; only a cancelled
                                  // Signup shows the auto chip.
                                  lifecycleStage:
                                    group.lifecycleStage === 'cancelled'
                                      ? 'cancelled' : undefined,
                                  lifecycleLabel:
                                    group.lifecycleStage === 'cancelled'
                                      ? group.lifecycleLabel
                                      : group.statuses.map((status) =>
                                        plainStatusLabel(status))
                                        .filter(Boolean).join(' · '),
                                  nextAction: null,
                                }} />))}
                          </>
                        ) : null}
                      </>
                    );
                  })()}
                </View>
              ))}
            </>
          )}
    </Screen>
  );
}

/**
 * Phone-number change verified by a WhatsApp code to the new number.
 * Old Signup action links stop working when the number changes.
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
      const shownCode = result.test_code ?? result.staging_demo_code ?? result.dev_code;
      if (shownCode) setCode(shownCode);
      setNotice(result.is_test_number
        ? 'Test number: no WhatsApp message was sent. The code is filled in below — tap Verify to confirm the change.'
        : shownCode
        ? 'Preview only: no WhatsApp message was sent. The code is filled in below — tap Verify to confirm the change.'
        : (result.detail
          ?? `A WhatsApp code was sent to ${newPhone.trim()}. Enter it to confirm the change.`));
    } catch (e) { setError(errText(e, 'Could not send the code.')); }
    finally { setBusy(false); }
  };
  const verify = async () => {
    if (code.trim().length !== 6) {
      setError('Enter the 6-digit code sent to the new number.');
      return;
    }
    const ok = await confirmAction('Change your phone number?',
      'Your login and volunteer record move to the new number. Old Signup action links stop working, and future codes go to the new number.',
      'Change number');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.verifyPhoneChange(code.trim(), currentProgram?.slug);
      await refreshSession();
      setNotice((result.detail ?? 'Phone number changed.')
        + (result.revoked_action_links
          ? ` ${result.revoked_action_links} old Signup action ${plural(result.revoked_action_links, 'link', 'links')} stopped working.` : '')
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
        record. Old Signup action links stop working when the number changes.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <TextField required label="New mobile number (WhatsApp)" value={newPhone}
        onChangeText={setNewPhone} keyboardType="phone-pad"
        placeholder="Mobile number" />
      <Button title={codeSent ? 'Resend code to new number' : 'Send code to new number'}
        variant={codeSent ? 'secondary' : 'primary'}
        onPress={request} loading={busy} />
      {codeSent ? (
        <>
          <TextField required label="6-digit code" value={code}
            onChangeText={(v) => setCode(v.replace(/\D/g, '').slice(0, 6))}
            keyboardType="number-pad" autoComplete="one-time-code"
            placeholder="123456" maxLength={6} />
          <Button title="Verify and change number" onPress={verify} loading={busy} />
        </>
      ) : null}
    </Screen>
  );
}

/**
 * Family profile: family fields, members, and per-member privacy
 * choices (Facebook/Instagram usernames are never collected). Save confirmations
 * render next to the button that was tapped (never off-screen).
 * Children under 18 get no username fields and no tagging choices.
 */
/** Preview as each privacy ring sees your family (server-built
 * from the same serializers, so preview = truth). */
function PrivacyPreviewCard() {
  const preview = useAsync(() => api.privacyPreview());
  const [ring, setRing] = useState<
    'volunteers' | 'team_and_family' | 'organizers'>('volunteers');
  if (preview.loading && !preview.data) return null;
  const data = preview.data;
  if (!data) return null;
  const rows: Record<typeof ring, string[]> = {
    volunteers: [
      `Family name and adult names: ${
        data.rings.volunteers.adult_names.join(', ') || 'your family'}`,
      data.rings.volunteers.profile_picture_visible
        ? 'Your profile picture'
        : 'Initials only, no profile picture',
      'No phone number, pickup address, payment details, '
        + 'attendees, or children',
    ],
    team_and_family: [
      data.rings.team_and_family.phone
        ? `Your phone: ${data.rings.team_and_family.phone}`
        : 'Your phone is hidden from the team by your choice',
      'Pickup address and payment details for that Signup',
      "Who is coming, including children's names",
    ],
    organizers: [
      `Your phone: ${data.rings.organizers.phone ?? ''} `
        + '(organizers always, to coordinate)',
      'Invite history: who was invited or declined',
      "Children's names for coordination",
    ],
  };
  return (
    <Card>
      <Text style={typography.heading}>Preview as…</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {([
          ['volunteers', 'Volunteer'],
          ['team_and_family', 'Signup team'],
          ['organizers', 'Organizer'],
        ] as const).map(([key, label]) => (
          <Chip key={key} label={label} selected={ring === key}
            onPress={() => setRing(key)} />
        ))}
      </View>
      {rows[ring].map((line) => (
        <Text key={line} style={typography.body}>• {line}</Text>
      ))}
    </Card>
  );
}

export function FamilyProfileScreen() {
  const navigation = useNav();
  const route = useRoute<RouteProp<MainStackParamList,
    'FamilyProfile'>>();
  const only = route.params?.section;
  const show = (s: string) => !only || only === s;
  const { currentProgram, refreshSession, user, hasFamily } = useAuth();
  const family = useAsync(() => api.myFamily());
  const slug = currentProgram?.slug;
  const whatsapp = useAsync(
    () => (slug ? api.myWhatsAppMessages(slug)
      : Promise.resolve(undefined)), [slug]);
  const [whatsappEnabled, setWhatsappEnabled] =
    useState<boolean | undefined>();
  const [form, setForm] = useState({
    name: '', home_address: '', zelle_handle: '', venmo_handle: '',
    paypal_handle: '', payment_display_name: '',
  });
  const [yourName, setYourName] = useState('');
  // One number per person: their mobile is their WhatsApp. There is
  // no second "WhatsApp number" field to confuse with it.
  const [memberEdits, setMemberEdits] = useState<Record<string, {
    name: string; phone: string; is_minor: boolean;
  }>>({});
  const [consent, setConsent] = useState({
    hide_phone: false, no_tagging: false, diagnostics_off: false,
    hide_profile_picture: false,
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  useEffect(() => {
    const f = family.data;
    if (f) {
      setForm({
        // Never prefill the placeholder: prompt for the real name.
        name: isPlaceholderFamilyName(f.name) ? '' : (f.name ?? ''),
        home_address: f.home_address ?? '',
        zelle_handle: f.zelle_handle ?? '',
        venmo_handle: f.venmo_handle ?? '',
        paypal_handle: f.paypal_handle ?? '',
        payment_display_name: f.payment_display_name ?? '',
      });
      setYourName(isPlaceholderPersonName(user?.name)
        ? '' : (user?.name ?? ''));
      const edits: typeof memberEdits = {};
      for (const m of f.members ?? []) {
        if (m.id) {
          edits[String(m.id)] = { name: m.name ?? '', phone: '',
            is_minor: Boolean(m.is_minor) };
        }
      }
      setMemberEdits(edits);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [family.data]);

  const members = family.data?.members ?? [];
  const digitsOf = (v?: string) => (v ?? '').replace(/\D/g, '');
  // Last 10 digits, so +1 / formatting differences still match
  // the signed-in adult to their own member record.
  const phoneKey = (v?: string) => digitsOf(v).slice(-10);
  const ownMember = members.find(
    (m) => m.phone && phoneKey(m.phone) === phoneKey(user?.phone));
  const ownMemberId = ownMember?.id;
  // Duplicate-family merge (server rule, join_requests.py): only
  // the sole adult with a number/login can ask to join another
  // family, merging this record in; children move with them and
  // adults without a number do not block. The my-family payload
  // carries no has_login flag, so adult + phone is the signal
  // (a login is a WhatsApp number); the server still enforces.
  const otherAdultLogins = members.filter((m) => !m.is_minor
    && m.phone?.trim() && m.id !== ownMember?.id);
  const isSoleAdultLogin = Boolean(ownMember && !ownMember.is_minor
    && otherAdultLogins.length === 0);
  const isEstablishedFamily = Boolean(ownMember
    && !ownMember.is_minor && otherAdultLogins.length > 0);
  // Privacy choices are personal (#25): own record only.
  const consentMember = ownMember && !ownMember.is_minor
    ? ownMember : undefined;

  useEffect(() => {
    if (consentMember) {
      const next = {
        hide_phone: false, no_tagging: false, diagnostics_off: false,
    hide_profile_picture: false,
      };
      for (const c of consentMember.consents ?? []) {
        if (c.kind in next) next[c.kind as keyof typeof next] = c.granted;
      }
      setConsent(next);
      // Device gate matches the saved choice immediately.
      setDiagnosticsOptedOut(next.diagnostics_off);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [consentMember?.id, family.data]);

  const [noticeSection, setNoticeSection] = useState<string>('top');
  const act = async (fn: () => Promise<string>, section = 'top') => {
    setBusy(true); setError(undefined); setNotice(undefined);
    setNoticeSection(section);
    try { setNotice(await fn()); await family.reload(); await refreshSession(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  const sectionNotice = (section: string) => (
    noticeSection === section && notice
      ? <Notice message={notice} tone="success" />
      : noticeSection === section && error
        ? <Notice message={error} tone="error" /> : null
  );

  if (family.loading) return <Screen><Loading /></Screen>;
  // A load failure is not "no family": only the server's explicit
  // no-family answer (and no family on the account) shows the
  // register form; anything else gets a retry, never a duplicate
  // registration prompt.
  const noFamilyYet = !family.data && !hasFamily
    && (!family.error || family.error.startsWith('No family yet'));
  if (family.error && !noFamilyYet) {
    return (
      <Screen>
        <Text style={typography.title}>Family profile</Text>
        <ErrorState
          message={`We could not load your family profile. ${family.error}`}
          onRetry={family.reload} />
      </Screen>
    );
  }
  if (!family.data) {
    return (
      <Screen>
        <Text style={typography.title}>Family profile</Text>
        <EmptyState title="No family profile yet"
          message="Enter your family name below to start volunteering." />
        <FindYourFamilyCard onJoined={() => {
          void family.reload(); void refreshSession();
        }} />
        <TextField required label="Family name" value={form.name}
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))}
          placeholder="e.g. Sharma family" />
        {sectionNotice('register')}
        <Button title="Add our family" loading={busy}
          onPress={() => void act(async () => {
            if (isPlaceholderFamilyName(form.name)) {
              throw new Error('Enter your real family name, so '
                + 'thank-you posts do not say My family.');
            }
            await api.createFamily({
              name: form.name.trim(), program_slug: currentProgram?.slug,
            });
            return 'Family added. Welcome!';
          }, 'register')} />
      </Screen>
    );
  }

  return (
    <Screen>
      <Text style={typography.title}>Family profile</Text>
      <IncomingFamilyJoinCard onDecided={() => {
        void family.reload(); void refreshSession();
      }} />
      {show('family') && ownMember && !ownMember.is_minor
        ? <FamilyInviteShareCard /> : null}
      {family.data.needs_family_name
        || isPlaceholderFamilyName(family.data.name) ? (
          <FindYourFamilyCard onJoined={() => {
            void family.reload(); void refreshSession();
          }} />
        ) : show('family') && isSoleAdultLogin ? (
          <FindYourFamilyCard variant="duplicate" onJoined={() => {
            void family.reload(); void refreshSession();
          }} />
        ) : show('family') && isEstablishedFamily ? (
          <Card>
            <Text style={typography.heading}>Duplicate family?</Text>
            <Text style={typography.body}>
              Your family already has another adult with a number,
              so it cannot be combined by one person asking. An
              adult in the other family can add your number from
              their family profile, or ask an organizer for help
              merging a duplicate family.
            </Text>
          </Card>
        ) : null}
      {show('whatsapp') ? (<>
      <Card>
        <Text style={typography.heading}>WhatsApp messages</Text>
        <ToggleRow label="WhatsApp messages"
          description={whatsapp.loading
            ? 'Loading your WhatsApp setting...'
            : whatsapp.error
              ? 'Could not load your WhatsApp setting. Tap Try again below.'
              : 'Signup offers, confirmations and reminders on WhatsApp. Turning this off stops those messages, but sign-in codes still arrive on WhatsApp. You can still pick Signups in the app. Changes save as you tap.'}
          value={whatsappEnabled ?? whatsapp.data?.enabled ?? false}
          disabled={whatsapp.loading || Boolean(whatsapp.error)}
          onChange={(v) => {
            if (!slug) return;
            const before = whatsappEnabled ?? whatsapp.data?.enabled ?? false;
            setWhatsappEnabled(v);
            void (async () => {
              setBusy(true); setError(undefined); setNotice(undefined);
              setNoticeSection('whatsapp');
              try {
                const result = await api.setMyWhatsAppMessages(slug, v);
                setWhatsappEnabled(result.enabled);
                setNotice(result.detail
                  ?? (v ? 'WhatsApp messages are on.'
                    : 'WhatsApp messages are off.'));
                await whatsapp.reload();
              } catch (e) {
                setWhatsappEnabled(before);
                setError(errText(e,
                  'That change did not save. It is back as it was.'));
              } finally { setBusy(false); }
            })();
          }} />
        {whatsapp.error ? (
          <Button title="Try again" variant="secondary"
            onPress={() => void whatsapp.reload()} />
        ) : null}
        {sectionNotice('whatsapp')}
      </Card>
      </>) : null}
      {show('family') ? (<>
      <Card>
        <Text style={typography.heading}>Family details</Text>
        {family.data.needs_family_name
          || isPlaceholderFamilyName(family.data.name) ? (
            <Notice tone="error"
              message="Add your real family name (for example Sharma family) so thank-you posts do not say My family." />
          ) : null}
        <TextField required label="Family name" value={form.name}
          placeholder="e.g. Sharma family"
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))} />
        <TextField required label="Your name" value={yourName}
          placeholder="e.g. Priya Sharma"
          onChangeText={setYourName} />
        <TextField label="Home address (for hosting; shared with contributors after they join)"
          value={form.home_address}
          onChangeText={(v) => setForm((f) => ({ ...f, home_address: v }))} />
        <Text style={typography.small}>
          Payment details for supply contributions. Shown only to
          your Signup team and organizers, never publicly or on
          WhatsApp.
        </Text>
        <TextField label="Zelle (email or phone, optional)"
          value={form.zelle_handle}
          onChangeText={(v) => setForm((f) => ({ ...f, zelle_handle: v }))} />
        <TextField label="Venmo (optional)" value={form.venmo_handle}
          onChangeText={(v) => setForm((f) => ({ ...f, venmo_handle: v }))} />
        <TextField label="PayPal (optional)" value={form.paypal_handle}
          onChangeText={(v) => setForm((f) => ({ ...f, paypal_handle: v }))} />
        <TextField label="Name on payment account (optional)"
          value={form.payment_display_name}
          onChangeText={(v) => setForm(
            (f) => ({ ...f, payment_display_name: v }))} />
        <Button title="Save" loading={busy}
          onPress={() => void act(async () => {
            if (isPlaceholderFamilyName(form.name)) {
              throw new Error('Enter your real family name, so '
                + 'thank-you posts do not say My family.');
            }
            if (yourName.trim()
              && !isPlaceholderPersonName(yourName)) {
              await api.updateMe({ name: yourName.trim() });
              if (ownMemberId) {
                await api.updateMember(ownMemberId,
                  { name: yourName.trim() });
              }
            }
            await api.updateMyFamily({
              name: form.name.trim(),
              home_address: form.home_address.trim(),
              zelle_handle: form.zelle_handle.trim(),
              venmo_handle: form.venmo_handle.trim(),
              paypal_handle: form.paypal_handle.trim(),
              payment_display_name: form.payment_display_name.trim(),
            });
            return 'Saved. Names updated everywhere.';
          }, 'family')} />
        {sectionNotice('family')}
      </Card>
      </>) : null}
      {show('members') ? (<>
      <Text style={typography.heading}>Family members</Text>
      {members.length === 0
        ? <EmptyState title="No members yet" message="Next: Add / finish family members below so everyone is thanked." />
        : members.map((m) => {
          const edit = memberEdits[String(m.id)] ?? {
            name: m.name ?? '', phone: '', is_minor: Boolean(m.is_minor),
          };
          const setEdit = (patch: Partial<typeof edit>) => setMemberEdits(
            (all) => ({ ...all, [String(m.id)]: { ...edit, ...patch } }));
          return (
            <Card key={String(m.id)}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <FamilyAvatar name={m.name}
                  avatarUrl={m.is_minor ? null : m.avatar_url} size={36} />
                <Text style={typography.body}>
                  {m.name}{m.is_primary ? ' · main contact' : ''}
                  {m.is_minor ? ' · child under 18, kept private' : ''}
                </Text>
              </View>
              {m.phone ? (
                <Text style={typography.small}>
                  Mobile / WhatsApp: {m.phone}
                </Text>
              ) : null}
              {m.is_minor ? (
                <Text style={typography.small}>
                  Children under 18 are kept private: no phone number,
                  no tagging in thank-you posts, never shown publicly.
                </Text>
              ) : null}
              {String(m.id) === String(ownMemberId) ? (
                <Text style={typography.small}>
                  This is you. Your name is edited above, so you only
                  enter it once.
                </Text>
              ) : (
                <>
                  <TextField label="Name" value={edit.name}
                    onChangeText={(v) => setEdit({ name: v })} />
                  <MemberAgeQuestion value={edit.is_minor}
                    onChange={(v) => setEdit(
                      { is_minor: v, phone: v ? '' : edit.phone })} />
                  {edit.is_minor ? (
                    <Text style={typography.small}>
                      No phone or login for this member.
                    </Text>
                  ) : null}
                  {!edit.is_minor && !m.phone ? (
                    <TextField
                      label="Their mobile number — also their WhatsApp (optional)"
                      value={edit.phone}
                      onChangeText={(v) => setEdit({ phone: v })}
                      keyboardType="phone-pad" placeholder="Mobile number"
                      hint="One number only. With it, they can sign in and Signups can reach them on WhatsApp." />
                  ) : null}
                  <Button title="Save" variant="secondary"
                    loading={busy}
                    onPress={() => m.id && void act(async () => {
                      if (!edit.name.trim()) {
                        throw new Error('Enter their name.');
                      }
                      await api.updateMember(m.id!, {
                        name: edit.name.trim(),
                        is_minor_override: edit.is_minor,
                        ...(!edit.is_minor && edit.phone.trim()
                          ? { phone: edit.phone.trim() } : {}),
                      });
                      return `${edit.name.trim()} saved.`;
                    }, `member:${m.id}`)} />
                </>
              )}
              {m.is_primary ? (
                <Text style={typography.small}>
                  Main contact — this member cannot be removed.
                </Text>
              ) : String(m.id) !== String(ownMemberId) && m.id ? (
                <Button title={`Remove ${m.name}`} variant="danger"
                  disabled={busy}
                  onPress={async () => {
                    const ok = await confirmAction(
                      `Remove ${m.name}?`,
                      'They will be removed from your family. Past Signups stay in your history, and you can add them again later.',
                      'Remove');
                    if (!ok) return;
                    void act(async () => {
                      await api.removeMember(m.id!);
                      return `${m.name} removed from your family.`;
                    }, `member:${m.id}`);
                  }} />
              ) : null}
              {sectionNotice(`member:${m.id}`)}
            </Card>
          );
        })}
      <Button title="Add / finish family members" variant="secondary"
        onPress={() => navigation.navigate('AddMembers')} />
      </>) : null}
      {show('privacy') ? (
        consentMember?.id ? (
        <Card>
          <Text style={typography.heading}>
            Who can see my information
          </Text>
          <Text style={typography.small}>
            Signed-in volunteers see your family name and profile
            picture so they can choose who to cook with. Only
            your Signup team and your own family see coordination
            details like phone, pickup address, and payment.
            Only organizers see who was invited or declined.
            Nothing personal is visible before sign-in. Only you
            can change your choices. Children are never shown to
            browsing volunteers.
          </Text>
          {([
            ['hide_phone', 'My phone: organizers only',
              'Off: your Signup team and family can see the number. Organizers can always see it to coordinate.'],
            ['hide_profile_picture', 'My picture: initials only',
              'Off: signed-in volunteers see your profile picture. On: initials only, everywhere.'],
            ['no_tagging', 'Do not tag me in thank-you posts',
              'Off: tagging is allowed. Facebook / Instagram usernames are never collected.'],
            ['diagnostics_off', 'Do not send app diagnostics',
              'Off: the app sends crash reports and simple usage totals (screens opened, Signups, invites) so organizers can fix problems. Never your number, name, address, messages, or payment details. On: nothing is sent.'],
          ] as const).map(([key, label, description]) => (
            <ToggleRow key={key} label={label} description={description}
              value={consent[key]}
              onChange={(v) => setConsent({ ...consent, [key]: v })} />
          ))}
          <Button title="Save" loading={busy}
            onPress={() => void (async () => {
              // #159: success returns to Profile; failure stays
              // here with the error and entered choices for retry.
              setBusy(true); setError(undefined); setNotice(undefined);
              setNoticeSection('privacy');
              try {
                await api.updateMemberConsents(consentMember.id!, consent);
                setDiagnosticsOptedOut(consent.diagnostics_off);
              } catch (e) {
                setError(errText(e, 'That did not go through.'));
                setBusy(false);
                return;
              }
              setBusy(false);
              if (only === 'privacy') {
                navigation.navigate('Tabs', { screen: 'Profile' });
              } else {
                setNotice('Privacy choices saved.');
                void family.reload(); void refreshSession();
              }
            })()} />
          {sectionNotice('privacy')}
        </Card>
        ) : (
          <Card>
            <Text style={typography.heading}>
              Who can see my information
            </Text>
            <Text style={typography.small}>
              Sign in with your own number to change your privacy
              choices. Children under 18 are kept private.
            </Text>
          </Card>
        )
      ) : null}
      {show('privacy') ? <PrivacyPreviewCard /> : null}
      {/* History / shelters / phone live in Profile sections. */}
    </Screen>
  );
}
