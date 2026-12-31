import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { api } from '../api/client';
import {
  Card, ErrorState, FilterRow, Loading, Screen, ScreenHeader,
  StatTiles,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';

/** Organizer Health & usage (telemetry Phase A, approved mock
 * Dec 27, 2026). Aggregates only from our own backend: no
 * per-person rows, hashed family ids server-side, 90-day
 * retention. Range last 7 / 30 days. */

const pct = (rate: number | null | undefined): string =>
  (rate === null || rate === undefined
    ? '—' : `${Math.round(rate * 100)}%`);
const hours = (value: number | null | undefined): string =>
  (value === null || value === undefined ? '—' : `${value}h`);
const ms = (value: number | null | undefined): string =>
  (value === null || value === undefined ? '>2500ms' : `${value}ms`);

const SOURCE_LABELS: Record<string, string> = {
  organizer: 'Organizer invites',
  auto: 'Volunteer invitations',
  auto_scheduling: 'Volunteer invitations',
  link: 'Generic link',
  manual: 'Manual',
};

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={{
      flexDirection: 'row', justifyContent: 'space-between',
      gap: 12, paddingVertical: 3,
    }}>
      <Text style={[typography.body, { flex: 1 }]}>{label}</Text>
      <Text style={typography.bodyStrong}>{value}</Text>
    </View>
  );
}

export function HealthUsageScreen() {
  const [days, setDays] = useState<'7' | '30'>('7');
  const usage = useAsync(
    () => api.healthUsage(days === '30' ? 30 : 7), [days],
    { pollMs: 60000 });
  const data = usage.data;

  return (
    <Screen onRefresh={usage.reload} refreshing={usage.refreshing}>
      <ScreenHeader eyebrow="Organizer" title="Health & usage"
        subtitle="App health, invites, Signups and delivery. Totals only, no personal details." />
      <FilterRow
        options={[['7', 'Last 7 days'], ['30', 'Last 30 days']]}
        value={days} onChange={setDays} />
      {usage.loading && !data ? <Loading />
        : usage.error && !data ? (
          <ErrorState message={usage.error} onRetry={usage.reload} />
        ) : data ? (<>
          <StatTiles tiles={[
            {
              value: data.cards.crash_free_pct === null
                ? '—' : `${data.cards.crash_free_pct}%`,
              label: `Crash-free · ${data.cards.js_error_count} JS errors`,
            },
            {
              value: ms(data.cards.api_p95_ms),
              label: `API p95 · ${pct(data.cards.api_5xx_rate)} errors`,
            },
            {
              value: pct(data.cards.invite_accept_rate),
              label: `Invite accept · median ${hours(data.cards.median_time_to_accept_hours)}`,
            },
            {
              value: pct(data.cards.host_fill_rate),
              label: `Host fill · ${data.signup_count} Signups`,
            },
          ]} />

          <Text style={typography.heading}>Invite funnel</Text>
          {Object.entries(data.invite_funnel_by_source)
            .filter(([, row]) => row.sent > 0)
            .map(([source, row]) => (
              <Card key={source}>
                <Text style={typography.bodyStrong}>
                  {SOURCE_LABELS[source] ?? source}
                </Text>
                <Row label="Sent" value={String(row.sent)} />
                <Row label="Accepted"
                  value={`${row.accepted} (${pct(row.accept_rate)})`} />
                <Row label="Declined / skipped / expired"
                  value={`${row.declined} / ${row.skipped} / ${row.expired}`} />
                <Row label="Median time to accept"
                  value={hours(row.median_time_to_accept_hours)} />
              </Card>
            ))}
          {Object.values(data.invite_funnel_by_source)
            .every((row) => row.sent === 0) ? (
              <Card><Text style={typography.small}>
                No invites sent in this range yet.
              </Text></Card>
            ) : null}
          <Card>
            <Row label="Alternate date picked"
              value={String(data.alternate_date.offers_alternate_taken)} />
            <Row label="Generic link accepted"
              value={`${data.generic_link.accepted} of ${data.generic_link.redemption_attempts} (${pct(data.generic_link.redemption_rate)})`} />
          </Card>

          <Text style={typography.heading}>Signup fill by shelter</Text>
          {data.signup_fill_by_shelter.length === 0 ? (
            <Card><Text style={typography.small}>
              No Signups in this range yet.
            </Text></Card>
          ) : data.signup_fill_by_shelter.map((row) => (
            <Card key={row.shelter_id}>
              <Text style={typography.bodyStrong}>{row.shelter_name}</Text>
              <Row label="Signups" value={String(row.signups)} />
              <Row label="Host filled"
                value={`${row.host_filled} (${pct(row.host_fill_rate)})`} />
              <Row label="Delivery filled"
                value={`${row.delivery_filled} (${pct(row.delivery_fill_rate)})`} />
              <Row label="Contributors" value={String(row.contributors)} />
            </Card>
          ))}

          <Text style={typography.heading}>Health checks</Text>
          <Card>
            <Row label="App opens" value={String(data.cards.app_open_count)} />
            <Row label="API requests"
              value={`${data.cards.api_request_count} · p50 ${ms(data.cards.api_p50_ms)}`} />
            <Row label="Sign-in codes"
              value={`${data.health.otp.verified} of ${data.health.otp.requested} verified (${pct(data.health.otp.success_rate)})`} />
            {Object.entries(data.health.whatsapp_by_template)
              .map(([template, row]) => (
                <Row key={template} label={`WhatsApp ${template}`}
                  value={`${row.sent} sent · ${row.failed} failed`} />
              ))}
            <Text style={typography.small}>
              Server health is checked daily. Reminder and
              volunteer invitation jobs run at 8:00 and 8:30 AM.
            </Text>
          </Card>

          <Text style={typography.heading}>Adoption</Text>
          <Card>
            {data.adoption.active_families_per_week.map((week) => (
              <Row key={week.week_start}
                label={`Week of ${week.week_start}`}
                value={`${week.active_families} active families`} />
            ))}
            {data.adoption.build_ota_distribution.map((row) => (
              <Row
                key={`${row.app_version}-${row.build_number}-${row.ota_update_id}`}
                label={`Version ${row.app_version || '?'} build ${row.build_number || '?'}`}
                value={`${row.families} families`} />
            ))}
            <Row label="On an older version"
              value={`${data.adoption.stale_version_families} families`} />
          </Card>

          <Text style={typography.heading}>Top app errors</Text>
          {data.top_js_errors.length === 0 ? (
            <Card><Text style={typography.small}>
              No app errors reported in this range.
            </Text></Card>
          ) : data.top_js_errors.map((row) => (
            <Card key={`${row.error_type}-${row.screen}-${row.ota_update_id}`}>
              <Text style={typography.bodyStrong}>{row.error_type}</Text>
              <Row label="Screen" value={row.screen || '—'} />
              <Row label="Count" value={String(row.count)} />
              <Row label="Last seen"
                value={row.last_seen.slice(0, 10)} />
            </Card>
          ))}
          <Text style={typography.small}>
            Diagnostics keep totals only and are deleted after{' '}
            {data.retention_days} days. Anyone can turn diagnostics
            off in Profile, My privacy choices.
          </Text>
        </>) : null}
    </Screen>
  );
}
