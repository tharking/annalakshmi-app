// Sewa Seattle / Annalakshmi branding: deep purple, maroon, gold, cream.
export const colors = {
  purple: '#3B1454', purpleLight: '#5B2A86', maroon: '#7B1E2B',
  // Gold darkened from #C99700 (2.65:1 on white) so chip borders and
  // other gold outlines are visible on cream (audit §4): ~4:1.
  gold: '#9A7600', goldLight: '#F3D27A', cream: '#FFF8E7',
  surface: '#FFFFFF', text: '#2A1836', muted: '#6B5B73',
  // Border darkened from #E7DCC8 (1.36:1 on white, nearly invisible)
  // to ~3.4:1 so card/input/row edges read on cream and white.
  border: '#9C8256', success: '#1E7B34', danger: '#B3261E', warning: '#8A6100',
};
export const spacing = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
export const radius = { sm: 8, md: 14, lg: 20 };
export const typography = {
  title: { fontSize: 28, lineHeight: 34, fontWeight: '700' as const, color: colors.purple },
  heading: { fontSize: 20, lineHeight: 26, fontWeight: '700' as const, color: colors.purple },
  body: { fontSize: 16, lineHeight: 23, color: colors.text },
  small: { fontSize: 14, lineHeight: 20, color: colors.muted },
};
export const TAGLINE = 'Together We Serve Better';
