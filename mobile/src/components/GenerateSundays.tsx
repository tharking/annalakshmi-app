import React, { useState } from 'react';
import { api } from '../api/client';
import type { Id } from '../api/types';
import { Button, CheckboxRow, confirmAction, Notice } from './ui';

/**
 * Generate the next 12 Sundays (all shelters the organizer runs, or
 * one shelter). Creating Sundays and offering one are separate:
 * the offer checkbox starts unchecked, and only then is the
 * soonest open Sunday offered to the next family whose
 * auto-scheduling is on with this as their main shelter.
 */
export function GenerateSundaysButton({ shelterId, shelterName, onDone }: {
  shelterId?: Id;
  shelterName?: string;
  onDone?: () => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [offerNext, setOfferNext] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const scope = shelterName ? ` for ${shelterName}`
    : shelterId ? ' for this shelter' : ' for all shelters';
  const run = async () => {
    const ok = await confirmAction(
      'Generate Sundays?',
      `This creates the next 12 Sundays${scope} that do not exist yet.`
      + (offerNext
        ? ' It also offers the soonest open Sunday to the next family '
          + 'with auto-scheduling on and this shelter as their main '
          + 'shelter. Families with auto-scheduling off, or no main '
          + 'shelter set, are skipped and named in the result.'
        : ' No Sunday is offered to anyone; offering is separate.'),
      'Generate Sundays');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.generateSundays(shelterId, 12, offerNext);
      const lines = [result.created_count
        ? `Generated ${result.created_count} new ${result.created_count === 1 ? 'Sunday' : 'Sundays'}${scope}.`
        : `No new Sundays needed${scope}. The next 12 already exist.`];
      for (const report of result.offer_reports ?? []) {
        if (report.offered) {
          lines.push(
            `Offered ${report.date} at ${report.shelter_name} to `
            + `${report.offered.family_name}`
            + `${report.offered.mapped_here ? ' (main shelter family)' : ''}.`);
        } else {
          lines.push(
            `No offer sent for ${report.date} at ${report.shelter_name}.`);
        }
        if (report.skipped.length) {
          lines.push(
            'Skipped: ' + report.skipped.map((x) =>
              `${x.family_name} (${x.reason_label})`).join('; ')
            + '. Turn on auto-scheduling and set a main shelter in '
            + 'Volunteers to include them next time.');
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
      <CheckboxRow
        label="Also offer the soonest open Sunday"
        description="Separate from creating Sundays. Offers it to the next family with auto-scheduling on and this as their main shelter."
        value={offerNext} onChange={setOfferNext} />
      <Button title={`Generate Sundays${shelterId ? '' : ' (all shelters)'}`}
        variant="secondary" loading={busy} onPress={() => void run()} />
    </>
  );
}
