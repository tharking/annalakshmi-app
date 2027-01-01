import React, { useState } from 'react';
import { Text } from 'react-native';
import { api } from '../api/client';
import type { Id } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { Button, Card, Notice, TextField } from './ui';

/** Cooking families on a Signup, ranked by meals. */
export function MealRankingCard({ shiftId }: { shiftId: Id }) {
  const ranking = useAsync(() => api.mealRanking(shiftId), [String(shiftId)]);
  const [meals, setMeals] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const data = ranking.data;
  if (!data?.families.length) return null;
  const canPledge = data.families.some((f) => f.is_mine);

  const save = async () => {
    setBusy(true); setError(undefined);
    try {
      await api.setMeals(shiftId, meals.trim());
      setMeals('');
      await ranking.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally { setBusy(false); }
  };

  return (
    <Card>
      <Text style={typography.heading}>Meals by family</Text>
      <Text style={typography.small}>
        {data.meals_total} of {data.meals_needed} meals planned
      </Text>
      {data.families.map((f, i) => (
        <Text key={i} style={typography.body}>
          {f.rank ? `${f.rank}. ` : ''}{f.family_name}{f.is_mine ? ' (you)' : ''}:{' '}
          {f.meals ? `${f.meals} meals` : 'not entered yet'}
        </Text>
      ))}
      {canPledge ? (
        <>
          {error ? <Notice tone="error" message={error} /> : null}
          <TextField label={`How many meals will you make? (1–${data.meals_needed})`}
            value={meals} onChangeText={setMeals} keyboardType="number-pad" />
          <Button title="Save meals" loading={busy} disabled={!meals.trim()}
            onPress={() => void save()} />
        </>
      ) : null}
    </Card>
  );
}
