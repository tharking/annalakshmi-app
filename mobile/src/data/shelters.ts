import type { Shelter } from '../api/types';
/**
 * The five starting shelters. Used ONLY as a labelled offline fallback for
 * pickers when GET shelters/ cannot be reached; the API list is the truth.
 * Negative ids make it obvious these are not server records.
 */
export const FALLBACK_SHELTERS: Shelter[] = [
  { id: -1, name: 'Porchlight', slug: 'porchlight' },
  { id: -2, name: "Helen's Place", slug: 'helens-place' },
  { id: -3, name: 'Auburn Shelter', slug: 'auburn-shelter' },
  { id: -4, name: 'Friends of Youth', slug: 'friends-of-youth' },
  { id: -5, name: "Sophia's Way", slug: 'sophias-way' },
];
