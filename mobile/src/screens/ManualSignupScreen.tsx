// Record a Signup manually (Kamal, Jan 1 2027): organizer form
// for a Signup arranged outside the app. One scrollable form,
// four numbered sections, sticky Preview & save. No status
// picker: outcome derives from date + team + pics.
import React, { useEffect, useMemo, useState } from 'react';
import { Image, Pressable, Text, View } from 'react-native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';

import { api } from '../api/client';
import type { Shelter, SupervisorFamily } from '../api/types';
import {
  Button, Card, Chip, Loading, Notice, Screen, TextField, ToggleRow,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { typography } from '../theme';
import type { MainStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<MainStackParamList, 'ManualSignup'>;
type Pic = { uri: string; name: string; type: string; consent: boolean;
  file?: Blob };

const errorMessage = (e: unknown) =>
  e instanceof Error ? e.message : 'Something went wrong.';
const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    + `-${String(d.getDate()).padStart(2, '0')}`;
};

function FamilyPicker({ label, families, selected, onSelect, multi }: {
  label: string; families: SupervisorFamily[];
  selected: string[]; onSelect: (ids: string[]) => void;
  multi?: boolean;
}) {
  const [query, setQuery] = useState('');
  const shown = families
    .filter((f) => f.name.toLowerCase().includes(query.toLowerCase()))
    .slice(0, 30);
  return (
    <View>
      <TextField label={`Search ${label}`} value={query}
        onChangeText={setQuery} placeholder="Family name" />
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {shown.map((f) => (
          <Chip key={f.family_id}
            label={f.is_demo ? `${f.name} · Test family` : f.name}
            selected={selected.includes(f.family_id)}
            onPress={() => onSelect(multi
              ? (selected.includes(f.family_id)
                ? selected.filter((id) => id !== f.family_id)
                : [...selected, f.family_id])
              : (selected.includes(f.family_id) ? [] : [f.family_id]))} />
        ))}
      </View>
      {shown.length === 0 ? (
        <Text style={typography.small}>No family matches.</Text>
      ) : null}
    </View>
  );
}

export function ManualSignupScreen({ navigation }: Props) {
  const { currentProgram, isOrganizer, isSupervisor,
    organizerShelterIds, canManageSetup } = useAuth();
  const slug = currentProgram?.slug ?? '';
  const [date, setDate] = useState(todayIso());
  const [shelters, setShelters] = useState<Shelter[]>([]);
  const [families, setFamilies] = useState<SupervisorFamily[]>([]);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [host, setHost] = useState<string[]>([]);
  const [delivery, setDelivery] = useState<string[]>([]);
  const [contributors, setContributors] = useState<string[]>([]);
  const [newHostName, setNewHostName] = useState('');
  const [newHostPhone, setNewHostPhone] = useState('');
  const [pics, setPics] = useState<Pic[]>([]);
  const [menu, setMenu] = useState('');
  const [note, setNote] = useState('');
  const [notify, setNotify] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);

  useEffect(() => {
    if (!slug) return;
    Promise.all([api.shelters(slug), api.programMembers(slug)])
      .then(([s, f]) => {
        setShelters(s.filter((sh) => sh.is_active !== false
          && (isSupervisor
            || organizerShelterIds.map(String).includes(String(sh.id)))));
        setFamilies(f
          .filter((m) => m.status !== 'inactive'
            && m.membership_status !== 'inactive'
            && (m.family_id || m.family?.id))
          .map((m) => ({
            family_id: String(m.family_id ?? m.family?.id),
            name: m.family_name ?? m.family?.name ?? 'Family',
            is_demo: m.family?.is_test_family,
          })));
      })
      .catch((e) => setError(errorMessage(e)))
      .finally(() => setLoading(false));
  }, [slug]);

  const isPast = date < todayIso();
  const isToday = date === todayIso();
  const when = isPast ? 'PAST' : isToday ? 'TODAY' : 'FUTURE';
  const weekday = useMemo(() => {
    const d = new Date(`${date}T12:00:00`);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(
      undefined, { weekday: 'long', month: 'long', day: 'numeric',
        year: 'numeric' });
  }, [date]);
  const pickedShelters = shelters.filter((s) => picked[String(s.id)]);
  const totalMeals = pickedShelters.reduce(
    (sum, s) => sum + (Number(picked[String(s.id)]) || 0), 0);
  const hostName = newHostName.trim()
    || families.find((f) => f.family_id === host[0])?.name;
  const deliveryName = families.find(
    (f) => f.family_id === delivery[0])?.name;
  const consentedPics = pics.filter((p) => p.consent).length;
  const derived = isPast
    ? (hostName
      ? (consentedPics > 0 ? 'Ready for post' : 'Pics needed')
      : 'Pick the host who served')
    : hostName ? 'Confirmed' : 'Needs a family';
  const notifyValue = notify ?? !isPast;
  const canSave = Boolean(slug && weekday && pickedShelters.length
    && totalMeals > 0 && (!isPast || hostName)
    && pics.every((p) => p.consent));

  const addPics = async () => {
    setError(null);
    const permission = await ImagePicker
      .requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      setError('Photo access is off. Turn it on in settings.');
      return;
    }
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.8,
      allowsMultipleSelection: true });
    if (result.canceled) return;
    setPics((prev) => [...prev, ...result.assets.map((asset) => ({
      uri: asset.uri,
      name: asset.fileName ?? `pic-${Date.now()}.jpg`,
      type: asset.mimeType ?? 'image/jpeg',
      consent: false,
      file: (asset as { file?: Blob }).file,
    }))]);
  };

  const save = async () => {
    if (!preview) { setPreview(true); return; }
    setBusy(true); setError(null);
    try {
      const photoIds: string[] = [];
      for (const pic of pics) {
        const form = new FormData();
        if (pic.file) form.append('image', pic.file, pic.name);
        else if (pic.uri.startsWith('blob:')
          || pic.uri.startsWith('data:')) {
          form.append('image', await (await fetch(pic.uri)).blob(),
            pic.name);
        } else {
          form.append('image', { uri: pic.uri, name: pic.name,
            type: pic.type } as unknown as Blob);
        }
        form.append('consent_confirmed', 'true');
        const uploaded = await api.uploadPhoto(form);
        photoIds.push(String(uploaded.id));
      }
      const result = await api.recordManualSignup(slug, {
        date,
        shelters: pickedShelters.map((s) => ({
          id: String(s.id),
          meals_needed: Number(picked[String(s.id)]),
        })),
        ...(newHostName.trim()
          ? { new_host_family: { name: newHostName.trim(),
              ...(newHostPhone.trim()
                ? { phone: newHostPhone.trim() } : {}) } }
          : host[0] ? { host_family_id: host[0] } : {}),
        ...(delivery[0] ? { delivery_family_id: delivery[0] } : {}),
        contributor_family_ids: contributors.filter(
          (id) => id !== host[0] && id !== delivery[0]),
        ...(menu.trim() ? { menu_text: menu.trim() } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
        notify: notifyValue,
        photo_ids: photoIds,
      });
      navigation.replace('SignupDetail', { shiftId: result.shift_id });
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  };

  if (!isOrganizer) {
    return (
      <Screen>
        <Notice tone="error"
          message="Only an organizer can record a Signup manually." />
      </Screen>
    );
  }
  if (loading) return <Screen><Loading /></Screen>;

  return (
    <Screen footer={(
      <Button title={preview ? `Save · ${derived}` : 'Preview & save'}
        loading={busy} disabled={!canSave}
        onPress={() => void save()} />
    )}>
      <Text style={typography.title}>Record a Signup manually</Text>
      <Text style={typography.small}>
        For a Signup arranged outside the app. Status is worked
        out from the day, team and pics. Existing Signups that
        day are reused, never duplicated.
      </Text>
      {error ? <Notice message={error} tone="error" /> : null}

      <Card>
        <Text style={typography.heading}>1 · Pick the day</Text>
        <TextField required label="Date (YYYY-MM-DD)" value={date}
          onChangeText={(v) => { setDate(v); setPreview(false); }}
          autoCapitalize="none" placeholder={todayIso()} />
        <Chip label={when} />
        {weekday ? <Text style={typography.body}>{weekday}</Text> : null}
        {weekday && !weekday.startsWith('Sunday') ? (
          <Text style={typography.small}>
            Not a Sunday. That is fine if service happened then.
          </Text>
        ) : null}
      </Card>

      <Card>
        <Text style={typography.heading}>2 · Shelters</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {shelters.map((s) => (
            <Chip key={String(s.id)} label={s.name}
              selected={Boolean(picked[String(s.id)])}
              onPress={() => {
                setPreview(false);
                setPicked((prev) => {
                  const next = { ...prev };
                  if (next[String(s.id)]) delete next[String(s.id)];
                  else next[String(s.id)] = String(s.meals_needed ?? 0);
                  return next;
                });
              }} />
          ))}
        </View>
        {pickedShelters.map((s) => (
          <TextField key={String(s.id)} required
            label={`Meals for ${s.name}`}
            value={picked[String(s.id)]}
            onChangeText={(v) => setPicked((prev) => ({
              ...prev, [String(s.id)]: v.replace(/[^0-9]/g, '') }))}
            keyboardType="number-pad" />
        ))}
        <Text style={typography.body}>{totalMeals} meals total</Text>
      </Card>

      <Card>
        <Text style={typography.heading}>3 · Team</Text>
        <Text style={typography.body}>Host family</Text>
        <FamilyPicker label="host family" families={families}
          selected={host} onSelect={(ids) => {
            setHost(ids); setPreview(false); }} />
        {canManageSetup ? (<>
          <TextField label="Or add a new host family"
            value={newHostName} onChangeText={setNewHostName}
            placeholder="Family name" />
          <TextField label="New family phone (optional)"
            value={newHostPhone} onChangeText={setNewHostPhone}
            keyboardType="phone-pad" placeholder="+1 ..." />
        </>) : null}
        <Text style={typography.body}>Delivery family</Text>
        {host[0] ? (
          <Button title="Same as host" variant="secondary"
            onPress={() => setDelivery(host)} />
        ) : null}
        <FamilyPicker label="delivery family" families={families}
          selected={delivery} onSelect={(ids) => {
            setDelivery(ids); setPreview(false); }} />
        <Text style={typography.body}>Contributing families</Text>
        <FamilyPicker label="contributing families" families={families}
          selected={contributors} multi
          onSelect={(ids) => {
            setContributors(ids); setPreview(false); }} />
      </Card>

      <Card>
        <Text style={typography.heading}>4 · Pics</Text>
        {isPast || isToday ? (<>
          <Text style={typography.small}>
            Consented pics move a past Signup to Ready for post.
            No pics still saves into Pics needed.
          </Text>
          {pics.map((pic, i) => (
            <View key={`${pic.uri}-${i}`}>
              <Image source={{ uri: pic.uri }}
                style={{ width: '100%', aspectRatio: 4 / 3,
                  borderRadius: 12 }} />
              <ToggleRow label="Consent confirmed for this pic"
                value={pic.consent}
                onChange={(v) => setPics((prev) => prev.map(
                  (p, j) => (j === i ? { ...p, consent: v } : p)))} />
              <Pressable accessibilityRole="button"
                accessibilityLabel="Remove pic"
                onPress={() => setPics((prev) =>
                  prev.filter((_, j) => j !== i))}>
                <Text style={typography.small}>Remove pic</Text>
              </Pressable>
            </View>
          ))}
          {pics.length ? (
            <Button title="Consent confirmed for all pics"
              variant="secondary"
              onPress={() => setPics((prev) =>
                prev.map((p) => ({ ...p, consent: true })))} />
          ) : null}
          <Button title="Add pics" variant="secondary"
            onPress={() => void addPics()} />
        </>) : (
          <Text style={typography.small}>
            Pics are added after delivery, from Complete Signup.
          </Text>
        )}
        <TextField label="Menu (optional)" value={menu}
          onChangeText={setMenu} placeholder="What was served" />
        <TextField label="Note (optional)" value={note}
          onChangeText={setNote} multiline
          placeholder="Anything organizers should know" />
        <ToggleRow label="Notify the team"
          description={isPast
            ? 'Off by default for past Signups.'
            : 'On by default for today and future Signups.'}
          value={notifyValue} onChange={setNotify} />
      </Card>

      {preview ? (
        <Card>
          <Text style={typography.heading}>Preview</Text>
          <Text style={typography.body}>
            {weekday} · {pickedShelters.map((s) => s.name).join(' + ')}
            {' '}· {totalMeals} meals
          </Text>
          <Text style={typography.small}>
            Host: {hostName ?? 'none yet'} · Delivery:{' '}
            {deliveryName ?? (hostName ? 'host' : 'none yet')} ·
            Contributors: {contributors.length} · Pics:{' '}
            {consentedPics}
          </Text>
          <Chip label={derived} />
          {isPast && hostName ? (
            <Text style={typography.small}>
              Credit and volunteer hours are recorded for the team.
            </Text>
          ) : null}
          <Text style={typography.small}>
            {notifyValue ? 'Team will be notified.'
              : 'Team will not be notified.'}
          </Text>
        </Card>
      ) : null}
    </Screen>
  );
}
