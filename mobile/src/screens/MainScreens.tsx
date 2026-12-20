import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { Offer, Shelter, Shift } from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, LogoHeader, Notice,
  Screen, ShelterPicker,
} from '../components/ui';
import { roleSummary, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime } from '../utils/format';
import { useShelters } from './OnboardingScreens';
import { ProgramSwitcher } from './ProgramScreens';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();

export function HomeScreen() {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer, hasFamily, user,
  } = useAuth();
  const offers = useAsync(
    () => (isVolunteer ? api.myOffers() : Promise.resolve([])), [isVolunteer]);
  const shifts = useAsync(
    () => api.shifts(currentProgram?.slug), [currentProgram?.slug]);
  const pending = (offers.data ?? []).filter((o) => o.status === 'offered');
  return (
    <Screen>
      <LogoHeader compact />
      <ProgramSwitcher />
      <Text style={typography.title}>Namaste{user?.name ? `, ${user.name}` : ''}</Text>
      <Text style={typography.body}>
        {currentProgram
          ? `${currentProgram.brand_name ?? currentProgram.name} · ${roleSummary(currentProgram)}. `
          : ''}
        {isVolunteer
          ? 'Your family serves as one unit, about 2 to 3 times a year. Offers arrive here and on WhatsApp: accept, decline, or choose an alternate.'
          : isSupervisor
            ? 'You supervise this program: shelters, volunteers, roster and channels are under Manage. No family profile is needed for your role.'
            : isCoordinator
              ? 'You coordinate shelter(s) in this program: assignments, applications, menus and recognition are under Manage. No family profile is needed for your role.'
              : 'Pick a program or join one as a volunteer family to get started.'}
      </Text>
      {isVolunteer ? (
        offers.loading ? <Loading />
          : offers.error ? <ErrorState message={offers.error} onRetry={offers.reload} />
          : pending.length ? (
            <Card>
              <Text style={typography.heading}>You have {pending.length} shift offer{pending.length > 1 ? 's' : ''}</Text>
              <Button title="Review offers" onPress={() => navigation.navigate('ShiftOffer')} />
            </Card>
          ) : <EmptyState title="No pending offers"
                message="We will message you on WhatsApp when your family is offered a date." />
      ) : null}
      {(isSupervisor || isCoordinator) ? (
        <Card>
          <Text style={typography.heading}>
            {isSupervisor ? 'Supervisor' : 'Coordinator'} tools
          </Text>
          <Button title="Manage" variant="secondary"
            onPress={() => navigation.navigate('ManageProgram')} />
          {isSupervisor ? (
            <>
              <Button title="Program roster" variant="secondary"
                onPress={() => navigation.navigate('Roster')} />
              <Button title="Volunteers" variant="secondary"
                onPress={() => navigation.navigate('Volunteers')} />
              <Button title="Recognition approval queue" variant="secondary"
                onPress={() => navigation.navigate('RecognitionQueue')} />
            </>
          ) : null}
        </Card>
      ) : null}
      <Card>
        <Text style={typography.heading}>Upcoming shifts</Text>
        {shifts.loading ? <Loading />
          : shifts.error ? <Text style={typography.small}>{shifts.error}</Text>
          : (shifts.data ?? []).length === 0
            ? <Text style={typography.small}>No shifts published yet.</Text>
            : (shifts.data ?? []).slice(0, 3).map((s) => (
                <Text key={String(s.id)} style={typography.body}>
                  {formatDate(s.date)}
                  {s.shelter?.name ? ` · ${s.shelter.name}` : ''}
                  {` · cook ${s.cook_family?.name ?? 'open'}, delivery ${s.delivery_family?.name ?? 'open'}`}
                </Text>))}
      </Card>
      {isVolunteer ? (
        <>
          <Button title="Open shifts (apply)" variant="secondary" onPress={() => navigation.navigate('OpenShifts')} />
          <Button title="My applications" variant="secondary" onPress={() => navigation.navigate('MyApplications')} />
          <Button title="Replacements" variant="secondary" onPress={() => navigation.navigate('Replacements')} />
          <Button title="My shelters" variant="secondary" onPress={() => navigation.navigate('MyShelters')} />
          <Button title="Waitlist" variant="secondary" onPress={() => navigation.navigate('Waitlist')} />
          <Button title="Cooking parties" variant="secondary" onPress={() => navigation.navigate('CookingParties')} />
          <Button title="Delivery run" variant="secondary" onPress={() => navigation.navigate('DeliveryRun')} />
        </>
      ) : null}
      <Button title="Menu / party card" variant="secondary" onPress={() => navigation.navigate('MenuPartyCard')} />
      <Button title="Recognition and awards" variant="secondary" onPress={() => navigation.navigate('Recognition')} />
      {!hasFamily && !isVolunteer ? (
        <Text style={typography.small}>
          No family/volunteer profile on this account. That is fine for
          supervisor/coordinator work; register a family only if you also
          want to volunteer (Profile tab).
        </Text>
      ) : null}
    </Screen>
  );
}

export function ShiftsScreen() {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer, coordinatorShelterIds,
  } = useAuth();
  const { data, error, loading, reload } = useAsync(
    () => api.shifts(currentProgram?.slug), [currentProgram?.slug]);
  const canManage = (shelterId?: string | number) => isSupervisor
    || (isCoordinator && shelterId !== undefined
      && coordinatorShelterIds.includes(String(shelterId)));
  const sorted = [...(data ?? [])].sort(
    (a, b) => String(a.date).localeCompare(String(b.date)));
  return (
    <Screen>
      <Text style={typography.title}>Shifts</Text>
      <Text style={typography.small}>
        {currentProgram?.brand_name ?? currentProgram?.name} · {roleSummary(currentProgram)}.
        Fair scheduling: every family is offered 2 to 3 services a year.
      </Text>
      {isVolunteer ? (
        <Button title="Open shifts — apply" variant="secondary"
          onPress={() => navigation.navigate('OpenShifts')} />
      ) : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : sorted.length === 0
          ? <EmptyState title="No shifts yet" message="Published shifts will appear here." />
          : sorted.map((s) => (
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
                {s.status ? <Chip label={s.status} /> : null}
                {canManage(s.shelter?.id) ? (
                  <Button title="Assign / manage shift" variant="secondary"
                    onPress={() => navigation.navigate('ShiftManage',
                      { shiftId: s.id })} />
                ) : null}
                {s.party_id ? (
                  <Button title="Cooking party invite card" variant="ghost"
                    onPress={() => navigation.navigate('PartyDetail',
                      { partyId: s.party_id! })} />
                ) : null}
              </Card>))}
      <Button title="Refresh" variant="ghost" onPress={reload} />
    </Screen>
  );
}

export function ShiftOfferScreen() {
  const { data, error, loading, reload } = useAsync(() => api.myOffers());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const [alternatesByOffer, setAlternatesByOffer] = useState<Record<string, Shift[]>>({});
  const act = async (offer: Offer, action: () => Promise<unknown>, done: string) => {
    setBusyId(String(offer.id)); setNotice(undefined); setActionError(undefined);
    try {
      const result = await action() as { alternates?: Shift[] } | undefined;
      if (result?.alternates?.length) {
        // Decline returns 3 alternate Sundays; keep them on screen to choose.
        setAlternatesByOffer((m) => ({ ...m, [String(offer.id)]: result.alternates ?? [] }));
        setNotice('No problem. Here are 3 other Sundays to choose from.');
      } else { setNotice(done); await reload(); }
    }
    catch (e) { setActionError(e instanceof Error ? e.message : 'That did not go through.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Shift offers</Text>
      <Text style={typography.small}>
        The same offer is sent on WhatsApp. Accepting here confirms your family;
        reminders and replacement help follow if plans change.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No offers right now"
              message="When your family is offered a date, it will appear here with 3 alternates." />
          : (data ?? []).map((offer) => {
              const alternates = alternatesByOffer[String(offer.id)] ?? offer.alternates ?? [];
              const busy = busyId === String(offer.id);
              return (
                <Card key={String(offer.id)}>
                  <Text style={typography.heading}>
                    {offer.shift?.shelter?.name ?? 'Shelter shift'}
                  </Text>
                  <Text style={typography.body}>{formatDate(offer.shift?.date)}</Text>
                  <Text style={typography.small}>
                    {offer.role ? `${offer.role} · ` : ''}
                    Cook: {offer.shift?.cook_family?.name ?? 'open'} · Delivery:{' '}
                    {offer.shift?.delivery_family?.name ?? 'open'}
                  </Text>
                  {offer.status ? <Chip label={offer.status} /> : null}
                  {offer.status === 'offered' ? (
                    <>
                      <Button title="Accept this date" loading={busy}
                        onPress={() => act(offer, () => api.acceptOffer(offer.id), 'Accepted. Thank you for serving.')} />
                      <Button title="Decline" variant="danger" disabled={busy}
                        onPress={() => act(offer, () => api.declineOffer(offer.id), 'Declined. We will offer the date to another family.')} />
                    </>
                  ) : null}
                  {offer.status === 'accepted' ? (
                    <Button title="Request a replacement" variant="secondary"
                      loading={busy}
                      onPress={() => act(offer, () => api.requestReplacement(offer.id),
                        'Replacement requested. Your family stays assigned until another family claims and the swap is confirmed.')} />
                  ) : null}
                  {alternates.length ? (
                    <View style={{ gap: 8 }}>
                      <Text style={typography.heading}>Or choose an alternate</Text>
                      {alternates.slice(0, 3).map((alt) => (
                        <Button key={String(alt.id)} variant="secondary" disabled={busy}
                          title={`${formatDate(alt.date)}${alt.shelter?.name ? ` · ${alt.shelter.name}` : ''}`}
                          onPress={() => act(offer, () => api.chooseAlternate(offer.id, alt.id),
                            'Alternate chosen. Thank you for serving.')} />
                      ))}
                    </View>
                  ) : null}
                </Card>
              );
            })}
    </Screen>
  );
}

export function WaitlistScreen() {
  const { shelters, offline, loading: sheltersLoading } = useShelters();
  const { data, error, loading, reload } = useAsync(() => api.waitlist());
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const join = async () => {
    if (!shelter) { setActionError('Pick a shelter first.'); return; }
    if (Number(shelter.id) < 0) { setActionError('You appear to be offline. Reconnect to join the waitlist.'); return; }
    setBusy(true); setActionError(undefined);
    try { await api.joinWaitlist(shelter.id); setNotice(`On the waitlist for ${shelter.name}.`); await reload(); }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Could not join the waitlist.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Waitlist</Text>
      <Text style={typography.body}>
        No shift in the next 3 months? Join the waitlist, or join a cooking
        party instead. Either way your family stays in the rotation.
      </Text>
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="Not on a waitlist" message="Pick a shelter below to join." />
          : (data ?? []).map((w) => (
              <Card key={String(w.id)}>
                <Text style={typography.body}>Shelter waitlist</Text>
                {w.position ? <Text style={typography.small}>Position {w.position}</Text> : null}
                {w.status ? <Chip label={w.status} /> : null}
              </Card>))}
      {sheltersLoading ? <Loading /> : (
        <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      <Button title="Join waitlist" onPress={join} loading={busy} />
    </Screen>
  );
}

export function CookingPartiesScreen() {
  const navigation = useNav();
  const { currentProgram, isVolunteer } = useAuth();
  const { data, error, loading, reload } = useAsync(
    () => api.parties(currentProgram?.slug), [currentProgram?.slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const requestJoin = async (id: string | number) => {
    setBusyId(String(id)); setNotice(undefined); setActionError(undefined);
    try {
      await api.requestToJoinParty(id);
      setNotice('Request sent. The host family accepts first; their address is shared only after they accept. Joining counts as a service.');
    } catch (e) { setActionError(e instanceof Error ? e.message : 'Could not send the request.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Cooking parties</Text>
      <Text style={typography.small}>
        Join another family&apos;s cooking party when no shift is open. The host
        accepts your request before any address is shared, and joining counts
        as a service for recognition.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No cooking parties listed"
              message="Parties open for guests will appear here. You can also join a shelter waitlist." />
          : (data ?? []).map((p) => (
              <Card key={String(p.id)}>
                <Text style={typography.heading}>{p.title ?? p.host_family?.name ?? 'Host family'}</Text>
                <Text style={typography.body}>
                  {formatDate(p.date)}{p.start_time ? ` · ${formatTime(p.start_time)}` : ''}
                  {p.area ? ` · ${p.area}` : ''}
                </Text>
                {p.capacity_guests !== undefined
                  ? <Text style={typography.small}>{Math.max(0, p.capacity_guests - (p.accepted_guest_count ?? 0))} guest spot(s) open</Text> : null}
                {p.address
                  ? <Text style={typography.body}>Address (host accepted): {p.address}</Text>
                  : <Text style={typography.small}>Address shared after the host accepts your request.</Text>}
                {p.my_join_status
                  ? <Chip label={`Your request: ${p.my_join_status}`} selected /> : null}
                <Button title="Invite card, menu and photos" variant="secondary"
                  onPress={() => navigation.navigate('PartyDetail', { partyId: p.id })} />
                {isVolunteer && !p.my_join_status ? (
                  <Button title="Request to join" loading={busyId === String(p.id)}
                    onPress={() => requestJoin(p.id)} />
                ) : null}
              </Card>))}
    </Screen>
  );
}

export function MenuPartyCardScreen() {
  const { data, error, loading, reload } = useAsync(() => api.menus());
  return (
    <Screen>
      <Text style={typography.title}>Menu / party card</Text>
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No menu published yet"
              message="Your coordinator publishes the menu and party card here before your shift." />
          : (data ?? []).map((m) => (
              <Card key={String(m.id)}>
                <Text style={typography.heading}>{m.name ?? 'Menu'}</Text>
                <Text style={typography.small}>
                  {m.category ?? ''}{m.serves ? ` · serves about ${m.serves}` : ''}
                </Text>
                {m.description ? <Text style={typography.body}>{m.description}</Text> : null}
                {m.recipe_notes ? <Text style={typography.small}>{m.recipe_notes}</Text> : null}
                {m.allergens ? <Text style={typography.small}>Allergens: {m.allergens}</Text> : null}
              </Card>))}
    </Screen>
  );
}

export function DeliveryRunScreen() {
  const { data, error, loading, reload } = useAsync(() => api.myDeliveryRuns());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const setStatus = async (id: string | number, status: string) => {
    setBusyId(String(id)); setActionError(undefined);
    try { await api.updateDeliveryStatus(id, status); await reload(); }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Could not update the delivery status.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Delivery run</Text>
      <Text style={typography.small}>
        Your phone number is shared only with the coordinator and, on delivery
        day, the delivery volunteer for your shift.
      </Text>
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No delivery run assigned"
              message="When your family has an accepted shift, the delivery details appear here." />
          : (data ?? []).map((run) => (
              <Card key={String(run.id)}>
                <Text style={typography.heading}>{run.shift?.shelter?.name ?? 'Shelter delivery'}</Text>
                <Text style={typography.body}>{formatDate(run.shift?.date)}</Text>
                {run.shift?.shelter?.address ? <Text style={typography.body}>{run.shift.shelter.address}</Text> : null}
                {run.notes ? <Text style={typography.small}>{run.notes}</Text> : null}
                {run.status ? <Chip label={run.status} /> : null}
                <Button title="On our way" variant="secondary" loading={busyId === String(run.id)}
                  onPress={() => setStatus(run.id, 'en_route')} />
                <Button title="Delivered" loading={busyId === String(run.id)}
                  onPress={() => setStatus(run.id, 'delivered')} />
              </Card>))}
    </Screen>
  );
}

export function RecognitionScreen() {
  const { shelters, offline } = useShelters();
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const { currentProgram } = useAuth();
  const recognition = useAsync(
    () => api.recognition(currentProgram?.slug), [currentProgram?.slug]);
  const awards = useAsync(
    () => api.awards(shelter && Number(shelter.id) > 0 ? shelter.id : undefined),
    [shelter?.id]);
  return (
    <Screen>
      <Text style={typography.title}>Recognition and awards</Text>
      <Text style={typography.body}>
        Per shelter, by services in the last 12 months: top 5 families are
        Platinum, the next 10 Gold, and every other serving family Silver.
        Cooking-party joins count as services.
      </Text>
      <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
      <Text style={typography.heading}>Awards{shelter ? ` · ${shelter.name}` : ''}</Text>
      {awards.loading ? <Loading /> : awards.error ? <ErrorState message={awards.error} onRetry={awards.reload} />
        : (awards.data ?? []).length === 0
          ? <EmptyState title="No awards published yet" message="Awards appear after services are recorded." />
          : (awards.data ?? []).map((a, i) => (
              <Card key={String(a.family_id ?? i)}>
                <Text style={typography.body}>{a.family_name ?? 'Family'}</Text>
                <Chip label={a.tier ?? 'Silver'} />
                {a.services_last_12m !== undefined
                  ? <Text style={typography.small}>{a.services_last_12m} service(s) in the last 12 months</Text> : null}
              </Card>))}
      <Text style={typography.heading}>Recent recognition</Text>
      {recognition.loading ? <Loading />
        : recognition.error ? <ErrorState message={recognition.error} onRetry={recognition.reload} />
        : (recognition.data ?? []).length === 0
          ? <EmptyState title="Nothing here yet" message="Thank-you posts for serving families will appear here." />
          : (recognition.data ?? []).map((r, i) => (
              <Card key={String(r.id ?? i)}>
                <Text style={typography.body}>{r.body ?? r.title ?? r.family_name ?? 'Thank you for serving.'}</Text>
                {r.shelter_name ? <Text style={typography.small}>{r.shelter_name}</Text> : null}
              </Card>))}
    </Screen>
  );
}

export function ProfilePrivacyScreen() {
  const navigation = useNav();
  const {
    user, signOut, currentProgram, isSupervisor, isCoordinator,
    isVolunteer, hasFamily, rolePrograms,
  } = useAuth();
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  return (
    <Screen>
      <Text style={typography.title}>Profile and privacy</Text>
      <Card>
        <Text style={typography.body}>
          {user?.name ?? 'Signed in'}{user?.phone ? ` · ${user.phone}` : ''}
        </Text>
        {currentProgram ? (
          <Text style={typography.small}>
            {currentProgram.brand_name ?? currentProgram.name} · {roleSummary(currentProgram)}
          </Text>
        ) : null}
        {rolePrograms.length > 1 ? (
          <Text style={typography.small}>
            Roles in other programs: {rolePrograms
              .filter((p) => p.slug !== currentProgram?.slug)
              .map((p) => `${p.brand_name ?? p.name} (${roleSummary(p)})`)
              .join(' · ')}
          </Text>
        ) : null}
        {hasFamily
          ? (family.loading ? <Loading />
            : family.error
              ? <Text style={typography.small}>Family profile: {family.error}</Text>
              : <Text style={typography.small}>
                  {family.data?.name ?? 'Family'}
                  {family.data?.members?.length
                    ? ` · ${family.data.members.length} member(s)` : ''}
                </Text>)
          : (
            <Text style={typography.small}>
              No family/volunteer profile on this account.
              {(isSupervisor || isCoordinator)
                ? ' That is fine — supervisor/coordinator work needs no family registration.'
                : ''}
            </Text>
          )}
      </Card>
      <ProgramSwitcher />
      {hasFamily || isVolunteer ? (
        <>
          <Button title="Family profile, members, FB/IG and privacy" variant="secondary"
            onPress={() => navigation.navigate('FamilyProfile')} />
          <Button title="My service history (all programs)" variant="secondary"
            onPress={() => navigation.navigate('MyHistory')} />
          <Button title="Join another program / shelter" variant="secondary"
            onPress={() => navigation.navigate('JoinProgram')} />
        </>
      ) : (
        <Button title="Register a family to volunteer (optional)" variant="secondary"
          onPress={() => navigation.navigate('JoinProgram')} />
      )}
      <Button title="Change phone number (WhatsApp verified)" variant="secondary"
        onPress={() => navigation.navigate('PhoneChange')} />
      <Card>
        <Text style={typography.heading}>Who sees what</Text>
        <Text style={typography.small}>
          Your address and phone are visible only to your coordinator and
          that Sunday&apos;s delivery volunteer. Date of birth and social
          IDs stay private unless you turn sharing on in the family
          profile. Minors are never shown publicly. A host address is
          shared only after the host accepts a join request.
        </Text>
      </Card>
      {(isSupervisor || isCoordinator) ? (
        <Button title="Manage (shelters, shifts, volunteers)" variant="secondary"
          onPress={() => navigation.navigate('ManageProgram')} />
      ) : null}
      {isSupervisor ? (
        <>
          <Button title="Program settings" variant="secondary"
            onPress={() => navigation.navigate('ProgramSettings')} />
          <Button title="WhatsApp / Facebook / Instagram settings" variant="secondary"
            onPress={() => navigation.navigate('ChannelSettings')} />
          <Button title="Add a shelter (supervisor)" variant="secondary"
            onPress={() => navigation.navigate('ShelterEdit', {})} />
        </>
      ) : null}
      <Button title="Sign out" variant="danger" onPress={() => void signOut()} />
    </Screen>
  );
}
