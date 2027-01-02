import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  editedByName, mergeThankYouPostRefresh, moveSelectedPhoto,
  normalizeThankYouPost, selectedPhotoIds, toggleSelectedPhoto,
  thankYouPhotoFileName,
} from '../src/utils/thankYouPost.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');
const pic = (id, extra = {}) => ({
  id, url: `https://example.test/${id}.jpg`,
  consent_confirmed: true, can_delete: true,
  selected: true, sort_order: null, ...extra,
});

// Contract payload: stored caption, auto caption, edited-by/at,
// details-changed, selection in sort_order; a non-consented pic
// flagged selected is still locked out of the selection.
const post = normalizeThankYouPost({
  shift: {
    id: 's1', date: '2026-12-27', lifecycle_stage: 'ready_for_post',
    shelter: { id: 'sh1', name: 'Porchlight' },
    cook_family: { id: 'f1', name: 'Sharma family' },
  },
  caption: 'Edited thanks',
  auto_caption: 'Auto thanks',
  caption_edited_by: { id: 'u1', name: 'Meenakshi Ji' },
  caption_edited_at: '2026-12-28T10:00:00Z',
  details_changed: true,
  photos: [
    pic('a', { sort_order: 2 }),
    pic('b', { sort_order: 1 }),
    pic('c', { selected: false }),
    pic('d', { consent_confirmed: false, sort_order: 0 }),
  ],
});
assert.equal(post.caption, 'Edited thanks');
assert.equal(post.auto_caption, 'Auto thanks');
assert.equal(editedByName(post.edited_by), 'Meenakshi Ji');
assert.equal(post.edited_at, '2026-12-28T10:00:00Z');
// Legacy edited_by/at names are still tolerated.
const legacyNames = normalizeThankYouPost({
  caption: 'Edited', auto_caption: 'Auto', photos: [],
  edited_by: { id: 'u2', name: 'Legacy Editor' },
  edited_at: '2026-12-27T09:00:00Z',
});
assert.equal(editedByName(legacyNames.edited_by), 'Legacy Editor');
assert.equal(legacyNames.edited_at, '2026-12-27T09:00:00Z');
assert.equal(post.details_changed, true);
assert.equal(post.read_only, false);
assert.deepEqual(selectedPhotoIds(post.photos), ['b', 'a'],
  'sort_order is post order, non-consented excluded');

// Authoritative zero selection stays zero (not re-defaulted).
const zero = normalizeThankYouPost({
  caption: 'Hi', auto_caption: 'Hi',
  photos: [pic('a', { selected: false })],
});
assert.deepEqual(selectedPhotoIds(zero.photos), []);

// Older payload with no selection fields defaults every consented
// pic selected in upload order; non-consented stays locked.
const legacy = normalizeThankYouPost({
  shift: { id: 's2', lifecycle_stage: 'ready_for_post' },
  caption: 'Auto',
  photos: [
    { id: 'a', image_url: 'https://example.test/a.jpg',
      consent_confirmed: true, can_delete: true },
    { id: 'b', image: 'https://example.test/b.jpg',
      consent_confirmed: false, can_delete: true },
    { id: 'c', image_url: 'https://example.test/c.jpg',
      consent_confirmed: true, can_delete: false },
  ],
});
assert.deepEqual(selectedPhotoIds(legacy.photos), ['a', 'c']);

// Completed / cancelled posts are read-only.
assert.equal(normalizeThankYouPost({
  caption: 'Done', auto_caption: 'Done', photos: [],
  shift: { id: 's3', lifecycle_stage: 'completed' },
}).read_only, true);
assert.equal(normalizeThankYouPost({
  caption: 'X', auto_caption: 'X', photos: [], read_only: true,
}).read_only, true);

// Tap order is post order; deselect keeps the pic (selection only);
// non-consented can never be selected; move earlier/later reorders.
let ids = ['b', 'a'];
ids = toggleSelectedPhoto(ids, post.photos[2]); // c joins at the end
assert.deepEqual(ids, ['b', 'a', 'c']);
ids = toggleSelectedPhoto(ids, post.photos[0]); // a left out
assert.deepEqual(ids, ['b', 'c']);
assert.deepEqual(toggleSelectedPhoto(ids, post.photos[3]), ids,
  'locked pic cannot be selected');
assert.deepEqual(moveSelectedPhoto(ids, 'c', -1), ['c', 'b']);
assert.deepEqual(moveSelectedPhoto(ids, 'c', 1), ids);
assert.equal(
  thankYouPhotoFileName('s 1', pic('a/b', {
    url: 'https://example.test/x.PNG?sig=1' }), 0),
  'thank-you-s-1-1-a-b.png');

// Refresh merge: unsaved caption/selection survive returning from
// Add pics; the new consented pic joins the end; a completed post
// wins and becomes read-only.
const fresh = normalizeThankYouPost({
  caption: 'Server caption', auto_caption: 'Auto',
  shift: { id: 's1', lifecycle_stage: 'ready_for_post' },
  photos: [pic('a'), pic('b'), pic('new')],
});
const merged = mergeThankYouPostRefresh({
  fresh, localCaption: 'My edit', localSelectedIds: ['b'],
  knownPhotoIds: ['a', 'b'], dirty: true,
});
assert.equal(merged.caption, 'My edit');
assert.deepEqual(merged.selectedIds, ['b', 'new']);
const completedFresh = normalizeThankYouPost({
  caption: 'Final', auto_caption: 'Auto',
  shift: { id: 's1', lifecycle_stage: 'completed' },
  photos: [pic('a')],
});
const mergedDone = mergeThankYouPostRefresh({
  fresh: completedFresh, localCaption: 'My edit',
  localSelectedIds: [], knownPhotoIds: ['a'], dirty: true,
});
assert.equal(mergedDone.post.read_only, true);
assert.equal(mergedDone.caption, 'Final');

// API client speaks the contract.
const client = read('src/api/client.ts');
for (const text of ['thankYouPost', 'updateThankYouPost',
  "method: 'PATCH'", 'normalizeThankYouPost']) {
  assert.ok(client.includes(text), `client: ${text}`);
}
assert.ok(!client.includes('sundayPost'), 'old read-only call gone');

// One editor in the queue Ready card and Signup detail post.
const editor = read('src/components/ThankYouPostEditor.tsx');
for (const text of [
  'Pics for this post', 'number = order', 'LOCKED',
  'No consent — cannot post', 'Delete this pic everywhere?',
  'tap the pic to deselect it instead', 'Add pics',
  'returnToPost: true', 'Reset to auto caption',
  'Signup details changed since this message',
  'Post with no pics?', 'Share caption + pics',
  'Posted — mark completed', 'read-only', 'Save draft',
  'selected_photo_ids', 'reset_caption: true', 'details_changed',
]) {
  assert.ok(editor.includes(text), `editor: ${text}`);
}
assert.ok(!editor.includes('reset: true'),
  'canonical reset_caption, never reset');
const types = read('src/api/types.ts');
assert.ok(types.includes('reset_caption?: boolean'),
  'patch type uses reset_caption');
assert.ok(types.includes('caption_edited_by'),
  'queue/home types carry caption_edited_by');
const queue = read('src/screens/CoordinatorScreens.tsx');
assert.ok(queue.includes('<ThankYouPostEditor'),
  'queue Ready card embeds the editor');
assert.ok(!queue.includes('Copy / share caption first'),
  'read-only Ready card gone');
const detail = read('src/screens/SignupDetailScreens.tsx');
assert.ok(detail.includes("navigation.navigate('ThankYouPostEditor'"),
  'Signup detail post opens the editor');
const nav = read('src/navigation/index.tsx');
assert.ok(nav.includes('name="ThankYouPostEditor"'), 'editor route');
assert.ok(!nav.includes("ThankYouPostEditor: 'thank-you-post"),
  'no editor-alone deep link; thank-you-post resolves to '
  + 'detail + section=post (signupDetailLink)');
const upload = read('src/screens/VolunteerScreens.tsx');
assert.ok(upload.includes('Back to thank-you post'),
  'Add pics returns to the editor');

// Share: expo-sharing lazily required with an absent-module
// fallback to caption + pic links; consent rechecked.
const share = read('src/utils/thankYouShare.ts');
for (const text of ["require('expo-sharing')", 'isAvailableAsync',
  "require('expo-file-system')", 'downloadFileAsync',
  'fallbackPhotos', 'consent_confirmed', 'canShare']) {
  assert.ok(share.includes(text), `share: ${text}`);
}
assert.ok(!share.includes("from 'expo-sharing'"),
  'no static expo-sharing import to crash older builds');
const pkg = JSON.parse(read('package.json'));
assert.ok(pkg.dependencies['expo-sharing'], 'expo-sharing installed');
assert.ok(pkg.dependencies['expo-file-system'],
  'expo-file-system installed');

console.log('thankyou-editor: ok');
