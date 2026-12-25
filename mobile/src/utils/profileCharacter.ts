/** Default profile character: ~100 Annalakshmi serving-character
 * variants, generated from parameters (no image assets, a few
 * Views). Assignment is a deterministic hash of the person's name,
 * so the same name always gets the same character on every device,
 * with nothing stored server-side. Pure + import-free for Node
 * unit tests (scripts/test-profile-character.mjs). */

export const PROFILE_CHARACTER_VARIANTS = 100;

export interface ProfileCharacter {
  variant: number;          // 0..99
  skin: string;
  hairColor: string;
  hairStyle: 'bun' | 'long' | 'short' | 'curly' | 'covered';
  outfit: string;           // sari/kurta palette
  outfitAccent: string;
  accessory: 'diya' | 'lotus' | 'pot' | 'leaf' | 'none';
  background: string;
  motif: 'dots' | 'arch' | 'rays' | 'plain';
}

const SKINS = ['#F2C9A0', '#E8B088', '#D69A6B', '#B97A4E', '#8D5A33', '#6B4226'];
const HAIR_COLORS = ['#241611', '#3A2418', '#120D0B', '#5A4632', '#7A7A7A'];
const HAIR_STYLES: ProfileCharacter['hairStyle'][] =
  ['bun', 'long', 'short', 'curly', 'covered'];
const OUTFITS: [string, string][] = [
  ['#4B1E6E', '#E8A90C'], // deep purple + gold
  ['#7A1F2B', '#FAE5B8'], // maroon + cream gold
  ['#1F5C4D', '#E8A90C'], // deep green + gold
  ['#B45A12', '#FFF3D6'], // marigold orange
  ['#8E2A6B', '#F6C453'], // magenta + gold
  ['#274690', '#F2C14E'], // indigo + gold
  ['#9C2B2E', '#F6C453'], // red + gold
  ['#5B3A8E', '#F2D492'], // violet + pale gold
];
const ACCESSORIES: ProfileCharacter['accessory'][] =
  ['diya', 'lotus', 'pot', 'leaf', 'none'];
const BACKGROUNDS = ['#FFF3D6', '#FBEED3', '#F3E8FF', '#FDE8E0', '#E6F2EC'];
const MOTIFS: ProfileCharacter['motif'][] =
  ['dots', 'arch', 'rays', 'plain'];

/** FNV-1a over the normalized name: stable across devices/runs. */
export function profileCharacterVariant(name: string): number {
  const normalized = name.trim().toLowerCase().replace(/\s+/g, ' ');
  let hash = 0x811c9dc5;
  for (let i = 0; i < normalized.length; i += 1) {
    hash ^= normalized.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash % PROFILE_CHARACTER_VARIANTS;
}

/** Small seeded PRNG so traits spread across the 100 variants
 * instead of moving in lockstep. */
function seeded(variant: number) {
  let state = (variant + 1) * 2654435761 >>> 0;
  return (count: number) => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state % count;
  };
}

export function profileCharacter(name: string): ProfileCharacter {
  const variant = profileCharacterVariant(name || 'Annalakshmi');
  const pick = seeded(variant);
  const [outfit, outfitAccent] = OUTFITS[pick(OUTFITS.length)];
  return {
    variant,
    skin: SKINS[pick(SKINS.length)],
    hairColor: HAIR_COLORS[pick(HAIR_COLORS.length)],
    hairStyle: HAIR_STYLES[pick(HAIR_STYLES.length)],
    outfit,
    outfitAccent,
    accessory: ACCESSORIES[pick(ACCESSORIES.length)],
    background: BACKGROUNDS[pick(BACKGROUNDS.length)],
    motif: MOTIFS[pick(MOTIFS.length)],
  };
}
