// Annalakshmi by Sewa Seattle — modern design system (approved
// Dec 24, 2026). Same brand colours, ranked jobs: purple leads,
// gold accents, maroon badges, cream softens to warm paper.
// Surfaces separate with hairlines + soft shadow, not brown outlines.
export const colors = {
  purple: '#4B1E6E', purpleDeep: '#3B1454', purpleLight: '#6D3FA0',
  purpleTint: '#F1EAF8', maroon: '#7B1E2B', maroonTint: '#F9E8EA',
  gold: '#9A7600', goldText: '#7A5E00', switchOff: '#6E6079', goldBright: '#E8B93C', goldLight: '#F3D27A',
  goldTint: '#FBF3DC',
  cream: '#FAF8F5', paper: '#FAF8F5', surface: '#FFFFFF',
  inputFill: '#F6F2EC', hairline: '#EDE6DA',
  text: '#211631', muted: '#6E6079',
  // Hairline, not an outline: cards/inputs read by surface + shadow.
  border: '#EDE6DA',
  success: '#1E7B34', successTint: '#E4F2E7',
  danger: '#B3261E', dangerTint: '#FDECEA',
  warning: '#8A6100', warningTint: '#FBF0D3',
};
export const spacing = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 };
export const radius = { sm: 10, md: 16, lg: 20, pill: 999 };
export const fonts = {
  regular: 'Inter-Regular', semibold: 'Inter-SemiBold', bold: 'Inter-Bold',
};
// 7-step scale. Ink headings, not purple; hierarchy by size/weight.
export const typography = {
  largeTitle: {
    fontFamily: fonts.bold, fontSize: 28, lineHeight: 34,
    letterSpacing: -0.5, color: colors.text,
  },
  title: {
    fontFamily: fonts.bold, fontSize: 24, lineHeight: 30,
    letterSpacing: -0.4, color: colors.text,
  },
  heading: {
    fontFamily: fonts.bold, fontSize: 19, lineHeight: 25,
    letterSpacing: -0.2, color: colors.text,
  },
  body: {
    fontFamily: fonts.regular, fontSize: 16, lineHeight: 23,
    color: colors.text,
  },
  bodyStrong: {
    fontFamily: fonts.semibold, fontSize: 16, lineHeight: 23,
    color: colors.text,
  },
  small: {
    fontFamily: fonts.regular, fontSize: 13.5, lineHeight: 19,
    color: colors.muted,
  },
  sectionLabel: {
    fontFamily: fonts.bold, fontSize: 12, lineHeight: 16,
    letterSpacing: 1.1, textTransform: 'uppercase' as const,
    color: colors.muted,
  },
};
export const shadow = {
  shadowColor: '#3B1454', shadowOpacity: 0.07, shadowRadius: 14,
  shadowOffset: { width: 0, height: 4 }, elevation: 2,
};
export const TAGLINE = 'Together We Serve Better';
