import React from 'react';
import { Text, View } from 'react-native';
import type { Shelter } from '../api/types';
import { typography } from '../theme';
import { nearbyMappingNote } from '../utils/nearbyShelters';
import { ShelterPicker } from './ui';

/** The one nearby-shelter picker used everywhere a family is
 * mapped to shelters (My shelters, Profile > Shelters we serve,
 * auto-scheduling turn-on, organizer volunteer page). Selecting a
 * shelter maps the family to it and its direct 10-mile neighbors;
 * the note names those neighbors when coordinates allow. */
export function NearbyShelterPicker({ shelters, selectedId,
  onSelect, subject = 'Your family' }: {
  shelters: Shelter[];
  selectedId?: Shelter['id'];
  onSelect: (s: Shelter) => void;
  /** "Your family" for the family itself, "This family" for an
   * organizer mapping another family. */
  subject?: string;
}) {
  const picked = shelters.find(
    (s) => String(s.id) === String(selectedId));
  return (
    <View style={{ gap: 8 }}>
      <ShelterPicker shelters={shelters} selectedId={selectedId}
        onSelect={onSelect} label="Select a nearby shelter" />
      <Text style={typography.small}>
        {nearbyMappingNote(picked, shelters, subject)}
      </Text>
    </View>
  );
}
