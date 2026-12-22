import React, { useState } from 'react';
import { api } from '../api/client';
import type { Id } from '../api/types';
import { Button, confirmAction, Notice } from './ui';

/**
 * Generate the next 12 Sundays (all shelters the organizer runs, or
 * one shelter). Generating also offers the soonest open Sunday per
 * shelter to the next family in rotation, so it always confirms
 * first and reports exactly what was created.
 */
export function GenerateSundaysButton({ shelterId, shelterName, onDone }: {
  shelterId?: Id;
  shelterName?: string;
  onDone?: () => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const scope = shelterName ? ` for ${shelterName}`
    : shelterId ? ' for this shelter' : ' for all shelters';
  const run = async () => {
    const ok = await confirmAction(
      'Generate Sundays?',
      `This creates the next 12 Sundays${scope} that do not exist yet, `
      + 'and offers the soonest open Sunday to the next family in '
      + 'rotation, preferring families mapped to the shelter. '
      + 'Families with no WhatsApp opt-in recorded are skipped and '
      + 'named in the result.',
      'Generate Sundays');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.generateSundays(shelterId, 12);
      const lines = [result.created_count
        ? `Generated ${result.created_count} new ${result.created_count === 1 ? 'Sunday' : 'Sundays'}${scope}.`
        : `No new Sundays needed${scope} — the next 12 already exist.`];
      for (const report of result.offer_reports ?? []) {
        if (report.offered) {
          lines.push(
            `Offered ${report.date} at ${report.shelter_name} to `
            + `${report.offered.family_name}`
            + `${report.offered.mapped_here ? ' (mapped to this shelter)' : ' (not mapped to this shelter)'}.`);
        } else {
          lines.push(
            `No offer sent for ${report.date} at ${report.shelter_name}.`);
        }
        if (report.skipped.length) {
          lines.push(
            'Skipped: ' + report.skipped.map((x) =>
              `${x.family_name} (${x.reason_label})`).join('; ')
            + '. Record a WhatsApp opt-in basis in Volunteers to '
            + 'include them next time.');
        }
      }
      setNotice(lines.join(' '));
      await onDone?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not generate Sundays.');
    } finally { setBusy(false); }
  };
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={`Generate Sundays${shelterId ? '' : ' (all shelters)'}`}
        variant="secondary" loading={busy} onPress={() => void run()} />
    </>
  );
}
