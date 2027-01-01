import React, { useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import { API_BASE_URL } from '../api/base';
import { colors, fonts } from '../theme';
import { ListRow, Notice } from './ui';

/**
 * Privacy / Terms pages live on the backend root (not /api/v1).
 * Derive from the API base so staging, local, and production each
 * link to their own pages (#21).
 */
export function legalUrl(page: 'privacy' | 'terms'): string {
  return `${API_BASE_URL.replace(/\/api\/v1\/?$/, '')}/${page}/`;
}

async function openLegal(
  page: 'privacy' | 'terms',
  onError: (message: string) => void,
): Promise<void> {
  try {
    await Linking.openURL(legalUrl(page));
  } catch {
    onError(page === 'privacy'
      ? 'Could not open the Privacy page. Please try again.'
      : 'Could not open the Terms page. Please try again.');
  }
}

/**
 * Quiet sign-in footer (Kamal, Dec 31): one small muted line under
 * "by Sewa Seattle", last in the scroll content, never sticky, so
 * the keyboard covers it and it never competes with the number
 * field. Tap height stays 44pt via padding; text scales with the
 * system font size.
 */
export function LegalFooterLinks({ fontSize }: { fontSize: number }) {
  const [error, setError] = useState<string | undefined>();
  const link = (page: 'privacy' | 'terms', label: string) => (
    <Pressable
      onPress={() => { setError(undefined); void openLegal(page, setError); }}
      accessibilityRole="link"
      accessibilityLabel={page === 'privacy' ? 'Privacy policy' : 'Terms of use'}
      hitSlop={4}
      style={({ pressed }) => [styles.footerLink, pressed && styles.pressed]}>
      <Text maxFontSizeMultiplier={2}
        style={[styles.footerText, { fontSize }]}>{label}</Text>
    </Pressable>
  );
  return (
    <View style={styles.footer}>
      <View style={styles.footerRow}>
        {link('privacy', 'Privacy')}
        <Text maxFontSizeMultiplier={2} accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
          style={[styles.footerText, styles.footerDot, { fontSize }]}>·</Text>
        {link('terms', 'Terms')}
      </View>
      {error ? <Notice message={error} tone="error" /> : null}
    </View>
  );
}

/** Same two links as Profile rows, under My privacy choices (#21). */
export function LegalProfileRows() {
  const [error, setError] = useState<string | undefined>();
  const row = (page: 'privacy' | 'terms', title: string, subtitle: string) => (
    <ListRow icon="document-text" title={title} subtitle={subtitle}
      onPress={() => { setError(undefined); void openLegal(page, setError); }} />
  );
  return (
    <>
      {row('privacy', 'Privacy policy', 'How we use your number and information')}
      {row('terms', 'Terms of use', 'Terms for using Annalakshmi')}
      {error ? <Notice message={error} tone="error" /> : null}
    </>
  );
}

const styles = StyleSheet.create({
  footer: { alignItems: 'center' },
  footerRow: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
    flexWrap: 'wrap',
  },
  footerLink: {
    minHeight: 44, justifyContent: 'center',
    paddingHorizontal: 6, paddingVertical: 10,
  },
  footerText: {
    fontFamily: fonts.regular, color: colors.muted,
    textDecorationLine: 'underline', textAlign: 'center',
  },
  footerDot: { textDecorationLine: 'none' },
  pressed: { opacity: 0.7 },
});
