// Complete Signup (Kamal, Dec 30 2026): one sheet. The host OKs
// delivery + pics + volunteers inline (view/add/delete pics,
// consent toggle, expand families, uncheck absentees), then one
// Complete tap defaults menu/supplies/invites and moves the
// Signup to Ready for post. The organizer thank-you post is the
// last action. Auto-completed Signups show the app label here.
import React, { useEffect, useState } from 'react';
import { Image, Modal, Pressable, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';

import { api } from '../api/client';
import type { HostSubmitPrefill, Shift } from '../api/types';
import {
  Button, Card, Chip, EmptyState, Loading, Notice, Screen,
  TextField, TextLink,
} from '../components/ui';
import { colors, typography } from '../theme';
import type { MainStackParamList } from '../navigation/types';
import { formatDate } from '../utils/format';
import { isPlaceholderFamilyName } from '../utils/displayName';
import { openSignup } from '../utils/openSignup';
import { WrapUpCard } from '../components/WrapUpCard';

const errorMessage = (e: unknown) =>
  e instanceof Error ? e.message : 'Something went wrong.';

type Props = NativeStackScreenProps<MainStackParamList, 'CompleteSignup'>;

function OkRow({ ok, text }: { ok: boolean; text: string }) {
  return (
    <Text style={[typography.body,
      { color: ok ? colors.success : colors.maroon }]}>
      {ok ? '✓ ' : '• '}{text}
    </Text>
  );
}

export function CompleteSignupScreen({ navigation, route }: Props) {
  const { shiftId } = route.params;
  const [shift, setShift] = useState<Shift | null>(null);
  const [prefill, setPrefill] = useState<HostSubmitPrefill | null>(null);
  const [absent, setAbsent] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [deleted, setDeleted] = useState<Set<string>>(new Set());
  const [consent, setConsent] = useState<Record<string, boolean>>({});
  const [familyName, setFamilyName] = useState('');
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const [s, p] = await Promise.all([
        api.shift(shiftId),
        api.hostSubmitPrefill(shiftId).catch(() => null),
      ]);
      setShift(s); setPrefill(p);
      setConsent(Object.fromEntries((p?.photos ?? [])
        .map((ph) => [ph.id, ph.consent_confirmed])));
    } catch (e) { setError(errorMessage(e)); }
  };
  useEffect(() => { void load(); }, [shiftId]);

  if (!shift) {
    return (
      <Screen>
        {error ? <Notice message={error} tone="error" /> : <Loading />}
      </Screen>
    );
  }
  const stage = shift.lifecycle_stage ?? '';
  const photos = (prefill?.photos ?? [])
    .filter((ph) => !deleted.has(ph.id));
  const consented = photos.filter((ph) => consent[ph.id]);
  const team = prefill?.team_families ?? [];
  const hostFamily = team.find((f) => f.role === 'host');
  const hostChecked = hostFamily
    ? hostFamily.members.filter((m) => !absent.has(m.id)).length
    : 0;
  const placeholder = Boolean(shift.cook_family
    && isPlaceholderFamilyName(shift.cook_family.name));
  const deliveryName = shift.delivery_family?.name;
  const places = [shift.shelter?.name ?? 'Shelter',
    ...(shift.linked_shifts ?? []).map((g) => g.name)].join(' + ');
  const alreadyDone = stage === 'ready_for_post'
    || stage === 'completed';
  // Pics never block completion (Kamal, Jan 1 2027).
  const canComplete = !alreadyDone && stage !== 'cancelled'
    && hostChecked > 0
    && (!placeholder || familyName.trim().length > 0);

  const toggle = (set: Set<string>, id: string,
    apply: (s: Set<string>) => void) => {
    const next = new Set(set);
    if (next.has(id)) next.delete(id); else next.add(id);
    apply(next);
  };

  const addPics = async (camera: boolean) => {
    setBusy(true); setError(null);
    try {
      const permission = camera
        ? await ImagePicker.requestCameraPermissionsAsync()
        : await ImagePicker.requestMediaLibraryPermissionsAsync();
      if (!permission.granted) {
        setError(camera ? 'Camera access is off. Turn it on in '
          + 'settings, or use Add pics.'
          : 'Photo access is off. Turn it on in settings.');
        return;
      }
      const result = camera
        ? await ImagePicker.launchCameraAsync({
          mediaTypes: ['images'], quality: 0.8 })
        : await ImagePicker.launchImageLibraryAsync({
          mediaTypes: ['images'], quality: 0.8,
          allowsMultipleSelection: true });
      if (result.canceled) return;
      for (const asset of result.assets) {
        const form = new FormData();
        const name = asset.fileName ?? `pic-${Date.now()}.jpg`;
        const webFile = (asset as { file?: Blob }).file;
        if (webFile) {
          form.append('image', webFile, name);
        } else if (asset.uri.startsWith('blob:')
          || asset.uri.startsWith('data:')) {
          form.append('image',
            await (await fetch(asset.uri)).blob(), name);
        } else {
          form.append('image', {
            uri: asset.uri, name,
            type: asset.mimeType ?? 'image/jpeg',
          } as unknown as Blob);
        }
        form.append('shift', String(shiftId));
        form.append('consent_confirmed', 'true');
        await api.uploadPhoto(form);
      }
      setNotice('Pics added with consent confirmed.');
      await load();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  const complete = async () => {
    setBusy(true); setError(null);
    try {
      for (const id of deleted) await api.deletePhoto(id);
      for (const ph of photos) {
        if (consent[ph.id] !== ph.consent_confirmed) {
          await api.setPhotoConsent(ph.id, consent[ph.id]);
        }
      }
      await api.completeSignup(shiftId, {
        absent_member_ids: [...absent],
        ...(familyName.trim()
          ? { family_name: familyName.trim() } : {}),
      });
      setNotice('Thank you. This Signup is ready for its '
        + 'thank-you post.');
      await load();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  return (
    <Screen footer={alreadyDone
      ? <Button title="Back to Signup"
          onPress={() => navigation.canGoBack()
            ? navigation.goBack()
            : openSignup(navigation, shiftId)} />
      : (
        <Button title="Complete Signup" loading={busy}
          disabled={!canComplete}
          onPress={() => void complete()} />
      )}>
      <Text style={typography.title}>Complete Signup</Text>
      <Text style={typography.heading}>
        {formatDate(shift.date)} · {places}
      </Text>
      <Text style={typography.small}>
        OK each part below, then tap Complete Signup. Menu,
        supplies and pending invites close with defaults. An
        organizer makes the thank-you post last.
      </Text>
      {shift.completion_label
        ? <Chip label={shift.completion_label} /> : null}
      {shift.completion_source === 'app' ? (
        <Notice message="Auto-closed by the app after the service day. The host did not need to confirm this Signup." />
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {alreadyDone ? (
        <Card>
          <Text style={typography.heading}>
            {stage === 'completed'
              ? 'Completed' : 'Ready for post'}
          </Text>
          <Text style={typography.small}>
            {shift.thank_you_no_pics
              ? 'No pics — text thank-you from family names and shelter.'
              : 'The organizer thank-you post is the last step.'}
          </Text>
          <Button title="View Signup"
            onPress={() => navigation.canGoBack()
              ? navigation.goBack()
              : openSignup(navigation, shiftId)} />
        </Card>
      ) : (<>
        <Card>
          <Text style={typography.heading}>
            1 · Food delivery completed
          </Text>
          <OkRow ok text={deliveryName
            ? `${deliveryName} delivered to ${places}`
            : `No delivery person was assigned — ${shift.cook_family?.name ?? 'the host'} delivered to ${places}`} />
          <Text style={typography.small}>
            {shift.total_meals ?? shift.meals_needed} planned meals
            count unless already recorded.
          </Text>
        </Card>
        <Card>
          <Text style={typography.heading}>2 · Pics reviewed</Text>
          {photos.length === 0 ? (
            <EmptyState title="No pics yet"
              message="Pics are optional and never block completion. With consented pics, an organizer makes the thank-you post; without pics the Signup simply closes." />
          ) : (
            <View style={{ flexDirection: 'row', flexWrap: 'wrap',
              gap: 10 }}>
              {photos.map((ph) => (
                <View key={ph.id} style={{ width: '30%', gap: 4 }}>
                  <Pressable accessibilityRole="imagebutton"
                    accessibilityLabel="View pic"
                    onPress={() => setPreview(ph.url ?? null)}>
                    {ph.url ? (
                      <Image source={{ uri: ph.url }}
                        style={{ width: '100%', aspectRatio: 1,
                          borderRadius: 10 }}
                        resizeMode="cover" />
                    ) : (
                      <Text style={typography.small}>Pic</Text>
                    )}
                  </Pressable>
                  <Pressable accessibilityRole="switch"
                    accessibilityState={{ checked: consent[ph.id] }}
                    accessibilityLabel="Consent confirmed for this pic"
                    onPress={() => setConsent({
                      ...consent, [ph.id]: !consent[ph.id] })}>
                    <Text style={[typography.small, {
                      color: consent[ph.id]
                        ? colors.success : colors.maroon }]}>
                      {consent[ph.id]
                        ? '✓ Consent confirmed'
                        : 'Tap to confirm consent'}
                    </Text>
                  </Pressable>
                  <TextLink title="Delete pic" onPress={() => {
                    toggle(deleted, ph.id, setDeleted);
                  }} />
                </View>
              ))}
            </View>
          )}
          {deleted.size ? (
            <TextLink title="Undo delete"
              onPress={() => setDeleted(new Set())} />
          ) : null}
          <OkRow ok text={consented.length
            ? `${consented.length} pic${consented.length === 1 ? '' : 's'} with consent — thank-you post will be queued`
            : 'No pics — that is fine, completion is not blocked'} />
          <Button title="Add pics" variant="secondary"
            loading={busy} onPress={() => void addPics(false)} />
          <Button title="Take photo" variant="secondary"
            loading={busy} onPress={() => void addPics(true)} />
        </Card>
        <Card>
          <Text style={typography.heading}>
            3 · Volunteers reviewed
          </Text>
          <Text style={typography.small}>
            Everyone is checked as attending. Expand a family and
            uncheck anyone who was absent; their hours are removed.
          </Text>
          {team.map((fam) => (
            <View key={fam.family_id} style={{ gap: 6 }}>
              <Pressable accessibilityRole="button"
                accessibilityLabel={`${fam.family_name} members`}
                onPress={() => toggle(expanded, fam.family_id,
                  setExpanded)}>
                <Text style={typography.body}>
                  {expanded.has(fam.family_id) ? '▾ ' : '▸ '}
                  {fam.family_name}
                  {fam.role === 'host' ? ' · host' : ''}
                </Text>
              </Pressable>
              {expanded.has(fam.family_id)
                ? fam.members.map((m) => {
                  const checked = !absent.has(m.id);
                  return (
                    <Pressable key={m.id} accessibilityRole="checkbox"
                      accessibilityState={{ checked }}
                      accessibilityLabel={`${m.name} attended`}
                      onPress={() => toggle(absent, m.id, setAbsent)}>
                      <Text style={[typography.body, {
                        color: checked
                          ? colors.success : colors.maroon }]}>
                        {checked ? '☑ ' : '☐ '}{m.name}
                        {m.is_minor ? ' (child)' : ''}
                      </Text>
                    </Pressable>
                  );
                }) : null}
            </View>
          ))}
          {hostFamily && hostChecked === 0 ? (
            <Notice tone="error"
              message="At least one host family member must stay checked as attending." />
          ) : null}
          {placeholder ? (<>
            <Notice tone="error"
              message="Add the host family's real name, so the thank-you post does not say 'My family'." />
            <TextField required label="Host family name"
              value={familyName} onChangeText={setFamilyName}
              placeholder="e.g. Sharma family" />
          </>) : null}
        </Card>
        <Text style={typography.small}>
          Defaults on completion: menu not set is handled outside
          the app, open supplies close as host provided, pending
          invites are cancelled, credit and hours are recorded
          once. Money is never completed by the app.
        </Text>
      </>)}
      <WrapUpCard s={shift} onChanged={() => void load()} />
      <Modal visible={preview !== null} transparent
        onRequestClose={() => setPreview(null)}>
        <Pressable style={{ flex: 1, backgroundColor: '#000000CC',
          alignItems: 'center', justifyContent: 'center' }}
          onPress={() => setPreview(null)}>
          {preview ? (
            <Image source={{ uri: preview }}
              style={{ width: '92%', height: '80%' }}
              resizeMode="contain" />
          ) : null}
          <Text style={{ color: '#FFFFFF' }}>Tap to close</Text>
        </Pressable>
      </Modal>
    </Screen>
  );
}
