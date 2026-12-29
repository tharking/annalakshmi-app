import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { typography } from '../theme';
import { formatDate, localTodayISO } from '../utils/format';
import { Button } from './ui';

const pad = (n: number) => String(n).padStart(2, '0');

/** A tap-to-pick calendar for past dates (value is YYYY-MM-DD). */
export function DateField({ label, value, onChange }: {
  label: string; value: string; onChange: (date: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(value.slice(0, 7));
  const today = localTodayISO();
  const [y, m] = month.split('-').map(Number);
  const blanks = new Date(y, m - 1, 1).getDay();
  const days = new Date(y, m, 0).getDate();
  const move = (by: number) => {
    const d = new Date(y, m - 1 + by, 1);
    setMonth(`${d.getFullYear()}-${pad(d.getMonth() + 1)}`);
  };
  const cell = { width: `${100 / 7}%` as const, minHeight: 40,
    alignItems: 'center' as const, justifyContent: 'center' as const };

  return (
    <View style={{ gap: 8 }}>
      <Text style={typography.small}>{label}</Text>
      <Button title={formatDate(value)} variant="secondary"
        onPress={() => { setMonth(value.slice(0, 7)); setOpen(!open); }} />
      {open ? (
        <View style={{ gap: 8 }}>
          <Text style={typography.heading}>
            {new Date(y, m - 1, 1).toLocaleDateString(undefined,
              { month: 'long', year: 'numeric' })}
          </Text>
          <Button title="Previous month" variant="secondary" onPress={() => move(-1)} />
          {month < today.slice(0, 7) ? (
            <Button title="Next month" variant="secondary" onPress={() => move(1)} />
          ) : null}
          <View style={{ flexDirection: 'row', flexWrap: 'wrap' }}>
            {['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'].map((d) => (
              <View key={d} style={cell}><Text style={typography.small}>{d}</Text></View>
            ))}
            {Array.from({ length: blanks }, (_, i) => <View key={`b${i}`} style={cell} />)}
            {Array.from({ length: days }, (_, i) => {
              const date = `${month}-${pad(i + 1)}`;
              const future = date > today;
              return (
                <Pressable key={date} style={cell} disabled={future}
                  accessibilityRole="button" accessibilityLabel={formatDate(date)}
                  onPress={() => { onChange(date); setOpen(false); }}>
                  <Text style={[typography.body,
                    future && { opacity: 0.3 },
                    date === value && { fontWeight: '700', textDecorationLine: 'underline' }]}>
                    {i + 1}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>
      ) : null}
    </View>
  );
}
