import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { api } from '../api/client';
import type { HostPlan, Shift } from '../api/types';
import { Button, Card, Chip, Notice, TextField } from './ui';
import { typography } from '../theme';
import { formatTime } from '../utils/format';

/** Host plan (Kamal, Jan 1 2027): cooking/pickup, delivery and
 * contributor toggles + cap, payment scope, handed over. Same
 * card for host/contributor/organizer; editing is host/organizer
 * (server enforces), pickup/payment fields are team-only. */
export function HostPlanCard({ s, onChanged }: {
  s: Shift; onChanged: () => void;
}) {
  const plan: HostPlan | undefined = s.host_plan;
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [draft, setDraft] = useState<Record<string, string>>({});
  if (!plan) return null;
  const id = s.primary_shift_id ?? s.id;
  const get = (key: string, fallback: string) =>
    draft[key] ?? fallback;
  const set = (key: string, value: string) =>
    setDraft((d) => ({ ...d, [key]: value }));

  const save = async (body: Record<string, unknown>,
    message = 'Host plan saved. Your team was notified.') => {
    setBusy(true); setNotice(undefined);
    try {
      await api.updateHostPlan(id, body);
      setNotice(message);
      setEditing(false);
      setDraft({});
      onChanged();
    } catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'Host plan could not be saved.');
    } finally { setBusy(false); }
  };

  const toggle = (key: 'delivery_open' | 'contributors_open'
    | 'delivery_help_needed', value: boolean) =>
    void save({ [key]: value });

  return (
    <Card>
      <Text style={typography.heading}>Cooking & pickup</Text>
      <Text style={typography.small}>
        Cooking: {plan.cooking_location_type === 'other'
          ? (plan.cooking_location_text || 'other place')
          : 'host home'}
        {plan.shelters?.length
          ? ` · ${plan.shelters.map(
            (x) => `${x.name} (${x.meals_needed})`).join(' + ')}`
          : ''}
        {plan.total_meals ? ` · ${plan.total_meals} meals total` : ''}
      </Text>
      {s.is_team_member || plan.can_edit ? (
        <Text style={typography.small}>
          Pickup{plan.pickup_time
            ? ` ${formatTime(plan.pickup_time)}` : ''}
          {plan.pickup_place ? ` · ${plan.pickup_place}` : ''}
          {plan.pickup_note ? `\n${plan.pickup_note}` : ''}
          {'\n'}Pickup place and note are shown to this Signup
          team and organizers only.
        </Text>
      ) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={plan.delivery_help_needed
          ? (plan.delivery_open ? 'Delivery help open'
            : 'Delivery help closed')
          : 'No delivery help needed'} />
        <Chip label={plan.contributors_open
          ? `Contributors open (${plan.contributor_count}`
            + `${plan.contributor_cap != null
              ? ` of ${plan.contributor_cap}` : ''})`
          : 'Contributor joins closed'} />
        {plan.handed_over ? <Chip label="✓ Handed over" /> : null}
        {plan.payment_scope ? (
          <Chip label={plan.payment_scope === 'signup_only'
            ? 'Payment: this Signup only'
            : 'Payment: family default'} />
        ) : null}
      </View>
      {notice ? <Notice message={notice} /> : null}
      {plan.can_edit ? (
        <>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            <Chip selected={plan.delivery_help_needed}
              label="Delivery help needed"
              onPress={() => toggle('delivery_help_needed',
                !plan.delivery_help_needed)} />
            <Chip selected={plan.delivery_open}
              label="Delivery role open"
              onPress={() => toggle('delivery_open',
                !plan.delivery_open)} />
            <Chip selected={plan.contributors_open}
              label="Contributor joins open"
              onPress={() => toggle('contributors_open',
                !plan.contributors_open)} />
          </View>
          {!editing ? (
            <Button title="Edit cooking & pickup" variant="secondary"
              onPress={() => setEditing(true)} />
          ) : (
            <>
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Chip selected={get('loc', plan.cooking_location_type)
                  === 'home'} label="Cook at host home"
                  onPress={() => set('loc', 'home')} />
                <Chip selected={get('loc', plan.cooking_location_type)
                  === 'other'} label="Cook elsewhere"
                  onPress={() => set('loc', 'other')} />
              </View>
              {get('loc', plan.cooking_location_type) === 'other' ? (
                <TextField label="Cooking place (team only)"
                  value={get('locText', plan.cooking_location_text ?? '')}
                  onChangeText={(v) => set('locText', v)} />
              ) : null}
              <TextField label="Pickup time (HH:MM, team only)"
                value={get('pickupTime',
                  plan.pickup_time?.slice(0, 5) ?? '')}
                onChangeText={(v) => set('pickupTime', v)}
                placeholder="10:30" />
              <TextField label="Pickup place (team only)"
                value={get('pickupPlace', plan.pickup_place ?? '')}
                onChangeText={(v) => set('pickupPlace', v)}
                placeholder="Host home, side door, hall…" />
              <TextField label="Note to team (team only)"
                value={get('pickupNote', plan.pickup_note ?? '')}
                onChangeText={(v) => set('pickupNote', v)} />
              <TextField label="Contributor cap (blank = no cap)"
                value={get('cap', plan.contributor_cap != null
                  ? String(plan.contributor_cap) : '')}
                onChangeText={(v) => set('cap', v)}
                keyboardType="number-pad" />
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Chip selected={get('scope',
                  plan.payment_scope ?? 'family_default')
                  === 'family_default'}
                  label="Payment: family default"
                  onPress={() => set('scope', 'family_default')} />
                <Chip selected={get('scope',
                  plan.payment_scope ?? 'family_default')
                  === 'signup_only'}
                  label="Payment: this Signup only"
                  onPress={() => set('scope', 'signup_only')} />
              </View>
              {get('scope', plan.payment_scope ?? 'family_default')
                === 'signup_only' ? (
                <>
                  <TextField label="PayPal for this Signup (optional)"
                    value={get('paypal', s.payment_handles?.paypal ?? '')}
                    onChangeText={(v) => set('paypal', v)}
                    autoCapitalize="none" />
                  <TextField label="Zelle for this Signup (optional)"
                    value={get('zelle', s.payment_handles?.zelle ?? '')}
                    onChangeText={(v) => set('zelle', v)}
                    autoCapitalize="none" />
                  <TextField label="Venmo for this Signup (optional)"
                    value={get('venmo', s.payment_handles?.venmo ?? '')}
                    onChangeText={(v) => set('venmo', v)}
                    autoCapitalize="none" />
                </>
              ) : (
                <Text style={typography.small}>
                  Family-default payment details are edited in
                  Contributions, and apply to all your Signups.
                </Text>
              )}
              <Button title="Save cooking & pickup" loading={busy}
                onPress={() => void save({
                  cooking_location_type: get('loc',
                    plan.cooking_location_type),
                  cooking_location_text: get('locText',
                    plan.cooking_location_text ?? ''),
                  pickup_time: get('pickupTime',
                    plan.pickup_time?.slice(0, 5) ?? '') || null,
                  pickup_place: get('pickupPlace',
                    plan.pickup_place ?? ''),
                  pickup_note: get('pickupNote',
                    plan.pickup_note ?? ''),
                  contributor_cap: get('cap',
                    plan.contributor_cap != null
                      ? String(plan.contributor_cap) : '').trim()
                    ? Number(get('cap', '')) : null,
                  payment_scope: get('scope',
                    plan.payment_scope ?? 'family_default'),
                  ...(get('scope', plan.payment_scope ?? '')
                    === 'signup_only' ? {
                      signup_paypal_handle: get('paypal',
                        s.payment_handles?.paypal ?? ''),
                      signup_zelle_handle: get('zelle',
                        s.payment_handles?.zelle ?? ''),
                      signup_venmo_handle: get('venmo',
                        s.payment_handles?.venmo ?? ''),
                    } : {}),
                })} />
            </>
          )}
          <Button
            title={plan.handed_over
              ? 'Undo handed over' : 'Mark handed over'}
            variant="secondary" loading={busy}
            onPress={() => {
              setBusy(true);
              void api.setHandedOver(id, !plan.handed_over)
                .then(() => { onChanged(); })
                .catch(() => setNotice('That did not go through.'))
                .finally(() => setBusy(false));
            }} />
        </>
      ) : null}
    </Card>
  );
}
