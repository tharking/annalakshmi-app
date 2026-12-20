// Sewa Seattle / Annalakshmi branding: deep purple, maroon, gold, cream.
export const colors = {
  purple: '#3B1454', purpleLight: '#5B2A86', maroon: '#7B1E2B',
  gold: '#C99700', goldLight: '#F3D27A', cream: '#FFF8E7',
  surface: '#FFFFFF', text: '#2A1836', muted: '#6B5B73',
  border: '#E7DCC8', success: '#1E7B34', danger: '#B3261E', warning: '#8A6100',
};
export const spacing = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
export const radius = { sm: 8, md: 14, lg: 20 };
export const typography = {
  title: { fontSize: 28, fontWeight: '700' as const, color: colors.purple },
  heading: { fontSize: 20, fontWeight: '700' as const, color: colors.purple },
  body: { fontSize: 16, color: colors.text },
  small: { fontSize: 14, color: colors.muted },
};
export const TAGLINE = 'Together We Serve Better';
