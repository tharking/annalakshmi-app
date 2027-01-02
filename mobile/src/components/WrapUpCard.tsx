import React, { useEffect, useState } from 'react';
import { Image, Text, View } from 'react-native';
import { api } from '../api/client';
import type { Shift } from '../api/types';
import { Card, Chip, Notice } from './ui';
import { typography } from '../theme';

type Preview = {
  caption: string; can_flag_pic: boolean; note: string;
  photos: { id: string; url?: string | null;
    flagged_for_removal?: boolean }[];
};

/** Wrap up row: thank-you preview + flag a pic (organizer still
 * selects/edits/posts). No change requests (Kamal, Jan 1 2027):
 * organizers edit date/meals/shelters/people directly in those
 * rows; host messages organizers outside the app. */
export function WrapUpCard({ s, onChanged }: {
  s: Shift; onChanged: () => void;
}) {
  const id = s.primary_shift_id ?? s.id;
  const [preview, setPreview] = useState<Preview | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  useEffect(() => {
    void api.thankYouPreview(id).then(setPreview)
      .catch(() => setPreview(undefined));
  }, [String(id)]);
  if (!preview) return null;
  return (
    <Card>
      <Text style={typography.heading}>Thank-you preview</Text>
      <Text style={typography.small}>{preview.note}</Text>
      {preview.caption ? (
        <Text style={typography.body}>{preview.caption}</Text>
      ) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {preview.photos.map((p) => (
          <View key={p.id} style={{ gap: 4 }}>
            {p.url ? (
              <Image source={{ uri: p.url }}
                style={{ width: 76, height: 76, borderRadius: 12 }}
                accessibilityLabel="Thank-you pic" />
            ) : null}
            {p.flagged_for_removal ? (
              <Text style={typography.small}>
                Flagged for organizer review
              </Text>
            ) : preview.can_flag_pic ? (
              <Chip label="Flag this pic"
                onPress={() => void api.flagThankYouPic(id, p.id)
                  .then((out) => { setPreview(out);
                    setNotice('Pic flagged. An organizer will decide.');
                    onChanged(); })
                  .catch((e) => setNotice(e instanceof Error
                    ? e.message : 'That did not go through.'))} />
            ) : null}
          </View>
        ))}
      </View>
      {notice ? <Notice message={notice} /> : null}
    </Card>
  );
}
