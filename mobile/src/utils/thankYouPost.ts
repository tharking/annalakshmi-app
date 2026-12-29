import type {
  Id, Shift, ThankYouPost, ThankYouPostPhoto,
} from '../api/types';

/**
 * Per-Signup thank-you post editor logic.
 *
 * Backend contract (organizer only):
 *   GET   shifts/<id>/post/
 *   PATCH shifts/<id>/post/ { caption?, selected_photo_ids?,
 *     reset_caption? }
 * Both return caption, auto_caption, caption_edited_by,
 * caption_edited_at (canonical; edited_by/at also tolerated),
 * details_changed and photos[{id,url,consent_confirmed,can_delete,
 * selected,sort_order}]. The normalizer also tolerates the older
 * payload (shift + caption + Photo rows with image/image_url and no
 * selection fields) so an older backend still opens readably: with
 * no selection fields at all, every consented pic defaults selected
 * in upload order. When selection fields are present they are
 * authoritative, including an intentional zero selection.
 */

type Raw = Record<string, unknown>;

const asRecord = (value: unknown): Raw =>
  (value && typeof value === 'object' ? value as Raw : {});
const asString = (value: unknown): string | undefined =>
  (typeof value === 'string' && value.trim() ? value : undefined);
const asBool = (value: unknown): boolean | undefined =>
  (typeof value === 'boolean' ? value : undefined);

function normalizePhoto(raw: unknown, index: number): {
  photo: ThankYouPostPhoto; hasSelected: boolean;
} | null {
  if (typeof raw === 'string') {
    // Bare URL (old queue payload): no id, so it can be shown but
    // never selected, shared or deleted from the editor.
    return {
      hasSelected: false,
      photo: {
        id: `url-${index}`, url: raw, consent_confirmed: false,
        can_delete: false, selected: false, sort_order: null,
      },
    };
  }
  const row = asRecord(raw);
  const url = asString(row.url) ?? asString(row.image_url)
    ?? asString(row.image);
  if (!url || row.id === undefined || row.id === null) return null;
  const sort = typeof row.sort_order === 'number'
    && Number.isFinite(row.sort_order) ? row.sort_order : null;
  return {
    hasSelected: typeof row.selected === 'boolean',
    photo: {
      id: row.id as Id,
      url,
      consent_confirmed: row.consent_confirmed === true,
      can_delete: row.can_delete === true,
      selected: row.selected === true,
      sort_order: sort,
    },
  };
}

export function normalizeThankYouPost(
  payload: unknown, fallbackShiftId?: Id,
): ThankYouPost {
  const raw = asRecord(payload);
  const shift = (raw.shift && typeof raw.shift === 'object'
    ? raw.shift as Shift : undefined);
  const shiftRaw = asRecord(raw.shift);
  const rows = (Array.isArray(raw.photos) ? raw.photos : [])
    .map(normalizePhoto)
    .filter((row): row is NonNullable<typeof row> => Boolean(row));
  const anySelection = rows.some((row) => row.hasSelected);
  const photos = rows.map(({ photo }) => ({
    ...photo,
    // No selection fields anywhere = untouched draft: default to
    // every consented pic. A non-consented pic is never selected,
    // whatever the payload claims.
    selected: photo.consent_confirmed
      && (anySelection ? photo.selected : true),
  }));
  const autoCaption = asString(raw.auto_caption)
    ?? asString(raw.caption) ?? asString(raw.post_caption)
    ?? asString(shiftRaw.post_caption) ?? '';
  const caption = asString(raw.caption) ?? asString(raw.post_caption)
    ?? asString(shiftRaw.post_caption) ?? autoCaption;
  const editedBy = raw.caption_edited_by ?? raw.edited_by
    ?? shiftRaw.thank_you_caption_edited_by ?? null;
  const stage = asString(raw.lifecycle_stage) ?? asString(raw.stage)
    ?? shift?.lifecycle_stage ?? asString(raw.status)
    ?? shift?.status;
  const completed = raw.completed === true
    || stage === 'completed' || Boolean(shift?.posted_at)
    || Boolean(asString(raw.posted_at));
  return {
    shift,
    shift_id: (raw.shift_id as Id | undefined) ?? shift?.id
      ?? fallbackShiftId ?? '',
    caption,
    auto_caption: autoCaption,
    edited_by: (editedBy as ThankYouPost['edited_by']) ?? null,
    edited_at: asString(raw.caption_edited_at)
      ?? asString(raw.edited_at)
      ?? asString(shiftRaw.thank_you_caption_edited_at) ?? null,
    details_changed: raw.details_changed === true,
    needs_family_name: raw.needs_family_name === true,
    family_name: asString(raw.family_name)
      ?? shift?.cook_family?.name ?? null,
    shelter_name: asString(raw.shelter_name)
      ?? shift?.shelter?.name ?? shift?.shelter_name ?? null,
    date: asString(raw.date) ?? shift?.date ?? null,
    lifecycle_stage: stage,
    completed,
    read_only: raw.read_only === true || completed
      || stage === 'cancelled',
    photos,
  };
}

/** Selected ids in post order (sort_order, then upload order).
 * Non-consented pics are excluded even if flagged selected. */
export function selectedPhotoIds(
  photos: ThankYouPostPhoto[],
): string[] {
  return photos
    .map((photo, index) => ({ photo, index }))
    .filter(({ photo }) => photo.selected && photo.consent_confirmed)
    .sort((a, b) => {
      const ao = a.photo.sort_order ?? Number.MAX_SAFE_INTEGER;
      const bo = b.photo.sort_order ?? Number.MAX_SAFE_INTEGER;
      return ao - bo || a.index - b.index;
    })
    .map(({ photo }) => String(photo.id));
}

export function selectedPhotosInOrder(
  photos: ThankYouPostPhoto[], ids: string[],
): ThankYouPostPhoto[] {
  const byId = new Map(photos.map((p) => [String(p.id), p]));
  return ids
    .map((id) => byId.get(id))
    .filter((p): p is ThankYouPostPhoto =>
      Boolean(p?.consent_confirmed));
}

/** Tap to include/exclude. Selecting appends, so tap order is post
 * order and the first selected pic is the cover. Deselecting only
 * leaves the pic out of this post; it stays on the Signup. A
 * non-consented pic can never be selected. */
export function toggleSelectedPhoto(
  ids: string[], photo: ThankYouPostPhoto,
): string[] {
  if (!photo.consent_confirmed) return ids;
  const id = String(photo.id);
  return ids.includes(id)
    ? ids.filter((row) => row !== id)
    : [...ids, id];
}

/** Move one selected pic earlier/later in the post order. */
export function moveSelectedPhoto(
  ids: string[], id: string, direction: -1 | 1,
): string[] {
  const index = ids.indexOf(id);
  const next = index + direction;
  if (index < 0 || next < 0 || next >= ids.length) return ids;
  const copy = [...ids];
  [copy[index], copy[next]] = [copy[next], copy[index]];
  return copy;
}

export function editedByName(
  editedBy: ThankYouPost['edited_by'],
): string | undefined {
  if (!editedBy) return undefined;
  if (typeof editedBy === 'string') return editedBy.trim() || undefined;
  return editedBy.name?.trim() || editedBy.display_name?.trim()
    || editedBy.family_name?.trim() || undefined;
}

export const sameSelection = (a: string[], b: string[]): boolean =>
  a.length === b.length && a.every((id, i) => id === b[i]);

/**
 * Merge a fresh server payload into unsaved local edits (returning
 * from Add pics, or another organizer touching the draft). The
 * local caption and selection survive; pics deleted elsewhere drop
 * out, and newly added consented pics join the end of the post.
 * A completed/cancelled post always wins: it becomes read-only.
 */
export function mergeThankYouPostRefresh(args: {
  fresh: ThankYouPost;
  localCaption: string;
  localSelectedIds: string[];
  knownPhotoIds: string[];
  dirty: boolean;
}): { post: ThankYouPost; caption: string; selectedIds: string[] } {
  const { fresh, localCaption, localSelectedIds, knownPhotoIds, dirty } =
    args;
  if (!dirty || fresh.read_only) {
    return {
      post: fresh,
      caption: fresh.caption,
      selectedIds: selectedPhotoIds(fresh.photos),
    };
  }
  const known = new Set(knownPhotoIds);
  const consented = new Set(fresh.photos
    .filter((p) => p.consent_confirmed).map((p) => String(p.id)));
  const kept = localSelectedIds.filter((id) => consented.has(id));
  const added = fresh.photos
    .filter((p) => p.consent_confirmed && !known.has(String(p.id)))
    .map((p) => String(p.id));
  return {
    post: fresh,
    caption: localCaption,
    selectedIds: [...kept, ...added.filter((id) => !kept.includes(id))],
  };
}

const PHOTO_EXTS = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'heif'];

/** Cache filename for sharing one selected pic, in post order. */
export function thankYouPhotoFileName(
  shiftId: Id, photo: ThankYouPostPhoto, order: number,
): string {
  const clean = (v: string) => v.replace(/[^a-zA-Z0-9_-]+/g, '-');
  const ext = /\.([a-zA-Z0-9]{2,5})(?:[?#]|$)/.exec(photo.url)?.[1]
    ?.toLowerCase();
  const safeExt = ext && PHOTO_EXTS.includes(ext) ? ext : 'jpg';
  return `thank-you-${clean(String(shiftId))}-${order + 1}-`
    + `${clean(String(photo.id))}.${safeExt}`;
}
