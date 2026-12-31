import React, { useState } from 'react';
import { TextField } from '../components/ui';

/** Shared by direct redemption and post-sign-in confirmation. */
export function useInviteEstimates() {
  const [meals, setMeals] = useState('');
  const [people, setPeople] = useState('');
  const fields = (
    <>
      <TextField label="Meals your family can cook (optional)"
        value={meals} onChangeText={setMeals} keyboardType="number-pad" />
      <TextField label="People coming from your family (optional)"
        value={people} onChangeText={setPeople} keyboardType="number-pad" />
    </>
  );
  const counts = (role?: string | null) => {
    if (!role || role === 'delivery') return undefined;
    if ([meals.trim(), people.trim()].some((v) =>
      v && (!/^[0-9]+$/.test(v) || Number(v) < 1 || Number(v) > 2147483647))) {
      throw new Error('Use positive whole numbers for estimates or leave them blank.');
    }
    return {
      ...(meals.trim() ? { meals_pledged: Number(meals) } : {}),
      ...(people.trim() ? { people_attending: Number(people) } : {}),
    };
  };
  return { fields, counts };
}
