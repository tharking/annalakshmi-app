import React, {
  useCallback, useEffect, useRef, useState,
} from 'react';
import {
  Image, Linking, Modal, Platform, Pressable, StyleSheet, Text, View,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api, ApiError } from '../api/client';
import type { Id, ThankYouPost, ThankYouPostPhoto } from '../api/types';
import {
  AppIcon, Button, confirmAction, ErrorState, Loading, Notice,
  TextField, TextLink,
} from './ui';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, radius, spacing, typography } from '../theme';
import { formatDate, formatTime } from '../utils/format';
import {
  editedByName, mergeThankYouPostRefresh, moveSelectedPhoto,
  sameSelection, selectedPhotoIds, selectedPhotosInOrder,
  toggleSelectedPhoto,
} from '../utils/thankYouPost';
import { shareThankYouPost } from '../utils/thankYouShare';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/**
 * The one per-Signup thank-you post editor (Kamal, Dec 28 2026),
 * used inline in the Thank-you queue Ready card and as the Signup
 * detail > Thank-you post subpage (section=post deep link).
 *
 * Tap a consented pic to include/leave it out; the number badge is
 * post order (first = cover), with move-earlier/later controls.
 * Deselecting keeps the pic on the Signup/Feed; the trash deletes
 * it everywhere after a confirm. Non-consented pics are locked.
 * The message is a stored draft: save keeps it for every organizer
 * (labelled edited-by), reset returns to the auto caption, and
 * host-detail changes after an edit are flagged, never silently
 * overwritten. Share sends caption + selected pics; marking posted
 * completes the Signup and the editor becomes read-only.
 */
export function ThankYouPostEditor({ shiftId, onCompleted }: {
  shiftId: Id;
  /** Queue: reload so the completed card leaves Ready. */
  onCompleted?: () => void | Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const [post, setPost] = useState<ThankYouPost | undefined>();
  const [caption, setCaption] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [savedCaption, setSavedCaption] = useState('');
  const [savedSelectedIds, setSavedSelectedIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | undefined>();
  const [busy, setBusy] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [zoomPhoto, setZoomPhoto] = useState<string | undefined>();
  const [fallbackPhotos, setFallbackPhotos] =
    useState<ThankYouPostPhoto[]>([]);
  const [familyNameInput, setFamilyNameInput] = useState('');
  const [appliedFamilyName, setAppliedFamilyName] =
    useState<string | undefined>();

  const dirty = caption !== savedCaption
    || !sameSelection(selectedIds, savedSelectedIds);
  const readOnly = Boolean(post?.read_only);
  const stage = post?.lifecycle_stage;
  const ready = stage === 'ready_for_post' && !readOnly;
  const needsName = Boolean(post?.needs_family_name) && !readOnly;
  const namePending = needsName
    && familyNameInput.trim() !== (appliedFamilyName ?? '');

  // Latest state for focus refreshes, which must merge around
  // unsaved edits instead of clobbering them.
  const stateRef = useRef({
    post, caption, selectedIds, dirty, busy, appliedFamilyName,
  });
  stateRef.current = {
    post, caption, selectedIds, dirty, busy, appliedFamilyName,
  };
  const loadSeq = useRef(0);

  const applySaved = useCallback((fresh: ThankYouPost) => {
    const ids = selectedPhotoIds(fresh.photos);
    setPost(fresh);
    setCaption(fresh.caption);
    setSelectedIds(ids);
    setSavedCaption(fresh.caption);
    setSavedSelectedIds(ids);
  }, []);

  const load = useCallback(async (mode: 'initial' | 'refresh') => {
    const seq = ++loadSeq.current;
    if (mode === 'initial') setLoading(true);
    try {
      const fresh = await api.thankYouPost(
        shiftId, stateRef.current.appliedFamilyName);
      if (seq !== loadSeq.current) return;
      const current = stateRef.current;
      if (mode === 'initial' || !current.post) {
        applySaved(fresh);
      } else {
        const merged = mergeThankYouPostRefresh({
          fresh,
          localCaption: current.caption,
          localSelectedIds: current.selectedIds,
          knownPhotoIds: current.post.photos.map((p) => String(p.id)),
          dirty: current.dirty,
        });
        setPost(merged.post);
        setCaption(merged.caption);
        setSelectedIds(merged.selectedIds);
        setSavedCaption(fresh.caption);
        setSavedSelectedIds(selectedPhotoIds(fresh.photos));
      }
      setLoadError(undefined);
    } catch (e) {
      if (seq !== loadSeq.current) return;
      const message = errText(e, 'Could not load the thank-you post.');
      if (mode === 'initial' || !stateRef.current.post) {
        setLoadError(message);
      } else {
        setError(message);
      }
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, [shiftId, applySaved]);

  useEffect(() => { void load('initial'); }, [load]);

  // Returning from Add pics (or another screen) refreshes around
  // unsaved edits; newly uploaded consented pics join the post.
  const focusedOnce = useRef(false);
  useFocusEffect(useCallback(() => {
    if (!focusedOnce.current) {
      focusedOnce.current = true;
      return;
    }
    if (!stateRef.current.busy) void load('refresh');
  }, [load]));

  if (loading && !post) return <Loading label="Loading thank-you post…" />;
  if (!post) {
    return (
      <ErrorState
        message={loadError ?? 'This thank-you post could not be loaded.'}
        onRetry={() => void load('initial')} />
    );
  }

  const selectedPhotos = selectedPhotosInOrder(post.photos, selectedIds);
  const originalIds = (ids: string[]): Id[] => {
    const byId = new Map(post.photos.map((p) => [String(p.id), p.id]));
    return ids.map((id) => byId.get(id) ?? id);
  };
  const editorName = editedByName(post.edited_by);
  const editedLine = editorName || post.edited_at
    ? `Edited${editorName ? ` by ${editorName}` : ''}`
      + `${post.edited_at
        ? ` · ${formatDate(post.edited_at.slice(0, 10))}`
          + ` ${formatTime(post.edited_at)}` : ''}`
    : undefined;

  const confirmZeroPics = async (): Promise<boolean> => {
    if (selectedIds.length) return true;
    return confirmAction(
      'Post with no pics?',
      'No pics are selected for this thank-you post. The message '
        + 'will be posted on its own. Pics left out stay on the '
        + 'Signup either way.',
      'Post with no pics');
  };

  /** Store caption + selection. Returns false when the organizer
   * cancels the zero-pics confirm or the save fails, so share /
   * mark-completed never run on an unsaved draft. */
  const saveDraft = async (options: {
    confirmZero?: boolean; quiet?: boolean;
  } = {}): Promise<boolean> => {
    if (readOnly) return true;
    if (!caption.trim()) {
      setError('Write the thank-you message first.');
      return false;
    }
    if (namePending) {
      setError('Use the host family name first, so the message '
        + 'thanks the right family.');
      return false;
    }
    if (!dirty) return true;
    if (options.confirmZero !== false && !(await confirmZeroPics())) {
      return false;
    }
    setBusy('save'); setError(undefined);
    if (!options.quiet) setNotice(undefined);
    try {
      const fresh = await api.updateThankYouPost(shiftId, {
        // Selection-only save: omit caption so the auto caption is
        // not stamped as an organizer edit (edited-by/at).
        ...(caption.trim() !== savedCaption.trim()
          ? { caption: caption.trim() } : {}),
        selected_photo_ids: originalIds(selectedIds),
      });
      applySaved(fresh);
      if (!options.quiet) {
        setNotice('Draft saved. Other organizers see this message '
          + 'and pic selection.');
      }
      return true;
    } catch (e) {
      setError(errText(e, 'The draft did not save.'));
      if (e instanceof ApiError && e.status === 409) {
        void load('refresh');
      }
      return false;
    } finally { setBusy(undefined); }
  };

  /** Zero pics is confirmed once per posting action, whether the
   * draft was already saved that way or saves now. */
  const ensureSavedForPost = async (): Promise<boolean> => {
    if (dirty) return saveDraft({ quiet: true });
    if (!caption.trim()) {
      setError('Write the thank-you message first.');
      return false;
    }
    if (namePending) {
      setError('Use the host family name first, so the message '
        + 'thanks the right family.');
      return false;
    }
    if (!readOnly && post.photos.some((p) => !p.consent_confirmed)) {
      // Consent withdrawn after selection: the pic shows locked
      // and unselected, but the server still holds it selected
      // and refuses mark-completed. Sync the consented selection
      // (selection-only PATCH, no caption stamp) to clear it.
      setBusy('save'); setError(undefined);
      try {
        const fresh = await api.updateThankYouPost(shiftId, {
          selected_photo_ids: originalIds(selectedIds),
        });
        applySaved(fresh);
      } catch (e) {
        setError(errText(e, 'The draft did not save.'));
        if (e instanceof ApiError && e.status === 409) {
          void load('refresh');
        }
        return false;
      } finally { setBusy(undefined); }
    }
    return confirmZeroPics();
  };

  const resetToAuto = async () => {
    const ok = await confirmAction(
      'Reset to auto caption?',
      'The edited message is replaced with a fresh caption from '
        + 'the host details. Your pic selection is kept.',
      'Reset message');
    if (!ok) return;
    setBusy('reset'); setError(undefined); setNotice(undefined);
    try {
      const fresh = await api.updateThankYouPost(shiftId, {
        reset_caption: true,
        selected_photo_ids: originalIds(selectedIds),
      });
      if (appliedFamilyName) {
        // Reset regenerates from host details, which still carry
        // the placeholder name: re-render with the real name so
        // the placeholder never comes back into the message.
        const named = await api.thankYouPost(
          shiftId, appliedFamilyName);
        setPost(named);
        setCaption(named.caption);
        setSelectedIds(selectedPhotoIds(fresh.photos));
        setSavedCaption(fresh.caption);
        setSavedSelectedIds(selectedPhotoIds(fresh.photos));
        setNotice('Message reset to the auto caption with the '
          + 'real family name. Save the draft to keep it.');
      } else {
        applySaved(fresh);
        setNotice('Message reset to the auto caption.');
      }
    } catch (e) {
      setError(errText(e, 'Could not reset the message.'));
      if (e instanceof ApiError && e.status === 409) {
        void load('refresh');
      }
    } finally { setBusy(undefined); }
  };

  const applyFamilyName = async () => {
    const name = familyNameInput.trim();
    if (!name) {
      setError('Type the real host family name first.');
      return;
    }
    if (dirty || editorName) {
      const ok = await confirmAction(
        'Regenerate the message with this name?',
        'The current message text is replaced with a fresh caption '
          + `thanking ${name}. Your pic selection is kept.`,
        'Use this name');
      if (!ok) return;
    }
    setBusy('name'); setError(undefined); setNotice(undefined);
    try {
      const fresh = await api.thankYouPost(shiftId, name);
      setAppliedFamilyName(name);
      setPost(fresh);
      setCaption(fresh.caption);
      setSelectedIds((ids) => ids.filter((id) => fresh.photos.some(
        (p) => String(p.id) === id && p.consent_confirmed)));
      setNotice(`Message now thanks ${name}. Save the draft to `
        + 'keep it.');
    } catch (e) {
      setError(errText(e, 'Could not use that family name.'));
    } finally { setBusy(undefined); }
  };

  const deletePhoto = async (photo: ThankYouPostPhoto) => {
    const ok = await confirmAction(
      'Delete this pic everywhere?',
      'It is removed from this Signup, the Feed and its thank-you '
        + 'post, and cannot be undone. To only leave it out of '
        + 'this post, tap the pic to deselect it instead.',
      'Delete pic');
    if (!ok) return;
    setBusy(`delete-${photo.id}`); setError(undefined);
    setNotice(undefined);
    try {
      await api.deletePhoto(photo.id);
      const id = String(photo.id);
      setPost((current) => (current ? {
        ...current,
        photos: current.photos.filter((p) => String(p.id) !== id),
      } : current));
      setSelectedIds((ids) => ids.filter((row) => row !== id));
      setSavedSelectedIds((ids) => ids.filter((row) => row !== id));
      setFallbackPhotos((rows) =>
        rows.filter((p) => String(p.id) !== id));
      setNotice('Pic deleted everywhere.');
    } catch (e) {
      setError(errText(e, 'Could not delete that pic.'));
    } finally { setBusy(undefined); }
  };

  const share = async () => {
    if (!(await ensureSavedForPost())) return;
    const count = selectedPhotos.length;
    if (count) {
      const ok = await confirmAction(
        'Share caption + pics?',
        Platform.OS === 'web'
          ? `The caption and ${count} selected pic`
            + `${count === 1 ? '' : 's'} are shared together where `
            + 'the browser supports it; otherwise the caption is '
            + 'copied and pic links are shown to save.'
          : `The caption is shared first, then the ${count} `
            + `selected pic${count === 1 ? '' : 's'} one by one in `
            + 'post order. If pic sharing is not in this app build '
            + 'yet, the caption is shared and pic links are shown '
            + 'to save instead.',
        'Share');
      if (!ok) return;
    }
    setBusy('share'); setError(undefined); setNotice(undefined);
    setFallbackPhotos([]);
    try {
      const result = await shareThankYouPost({
        shiftId, caption: caption.trim(), photos: selectedPhotos,
      });
      setFallbackPhotos(result.fallbackPhotos);
      if (result.kind === 'fallback'
        && !result.fallbackPhotos.length) {
        setError(result.message);
      } else {
        setNotice(result.message);
      }
    } catch (e) {
      setError(errText(e, 'Sharing did not open. Try again.'));
    } finally { setBusy(undefined); }
  };

  const markCompleted = async () => {
    if (!(await ensureSavedForPost())) return;
    const ok = await confirmAction(
      'Mark this Signup as posted?',
      'Only do this after the thank-you post is actually posted. '
        + 'It moves to completed and this editor becomes read-only.',
      'Yes, posted');
    if (!ok) return;
    setBusy('complete'); setError(undefined); setNotice(undefined);
    try {
      await api.confirmSignupPosted(
        shiftId, appliedFamilyName
          ?? (familyNameInput.trim() || undefined));
      setPost((current) => (current ? {
        ...current, completed: true, read_only: true,
        lifecycle_stage: 'completed',
      } : current));
      setNotice('Marked completed. Thank you!');
      await onCompleted?.();
    } catch (e) {
      setError(errText(e, 'Could not mark posted.'));
      if (e instanceof ApiError && e.status === 409) {
        void load('refresh');
      }
    } finally { setBusy(undefined); }
  };

  const tile = (photo: ThankYouPostPhoto, index: number) => {
    const id = String(photo.id);
    const order = selectedIds.indexOf(id);
    const selected = order >= 0 && photo.consent_confirmed;
    const locked = !photo.consent_confirmed;
    const label = locked
      ? `Pic ${index + 1}, locked. No consent confirmed, so it `
        + 'can never be selected or posted.'
      : selected
        ? `Pic ${index + 1}, selected, number ${order + 1} in the `
          + `post${order === 0 ? ', the cover' : ''}. `
          + 'Tap to leave it out of this post.'
        : `Pic ${index + 1}, not selected. Tap to include it in `
          + 'this post.';
    return (
      <View key={id} style={styles.tile}>
        <Pressable
          disabled={readOnly || locked || Boolean(busy)}
          accessibilityRole="checkbox"
          accessibilityLabel={label}
          accessibilityState={{
            checked: selected, disabled: readOnly || locked,
          }}
          onPress={() => {
            setSelectedIds((ids) => toggleSelectedPhoto(ids, photo));
            setNotice(undefined);
          }}
          style={({ pressed }) => [
            styles.tileImageWrap,
            selected && styles.tileSelected,
            locked && styles.tileLocked,
            pressed && styles.pressed,
          ]}>
          <Image source={{ uri: photo.url }} style={styles.tileImage}
            resizeMode="cover" accessibilityLabel={`Service pic ${index + 1}`} />
          {locked ? (
            <View style={styles.lockBadge}>
              <AppIcon name="lock-closed" size={12} color="#FFFFFF" />
              <Text style={styles.lockBadgeText}>LOCKED</Text>
            </View>
          ) : (
            <View style={[styles.orderBadge,
              !selected && styles.orderBadgeEmpty]}>
              {selected
                ? <Text style={styles.orderBadgeText}>{order + 1}</Text>
                : null}
            </View>
          )}
          {selected && order === 0 ? (
            <View style={styles.coverBadge}>
              <Text style={styles.coverBadgeText}>Cover</Text>
            </View>
          ) : null}
          {locked ? (
            <View style={styles.lockedLabel}>
              <Text style={styles.lockedLabelText}>
                No consent — cannot post
              </Text>
            </View>
          ) : null}
        </Pressable>
        <View style={styles.tileControls}>
          {!readOnly && selected ? (<>
            <Pressable
              disabled={Boolean(busy) || order === 0}
              accessibilityRole="button"
              accessibilityLabel={`Move pic ${index + 1} earlier in the post`}
              accessibilityState={{ disabled: order === 0 }}
              hitSlop={6}
              onPress={() => setSelectedIds(
                (ids) => moveSelectedPhoto(ids, id, -1))}
              style={[styles.tileControl,
                order === 0 && styles.tileControlDisabled]}>
              <AppIcon name="chevron-back" size={16}
                color={colors.purple} />
            </Pressable>
            <Pressable
              disabled={Boolean(busy)
                || order === selectedIds.length - 1}
              accessibilityRole="button"
              accessibilityLabel={`Move pic ${index + 1} later in the post`}
              accessibilityState={{
                disabled: order === selectedIds.length - 1 }}
              hitSlop={6}
              onPress={() => setSelectedIds(
                (ids) => moveSelectedPhoto(ids, id, 1))}
              style={[styles.tileControl,
                order === selectedIds.length - 1
                && styles.tileControlDisabled]}>
              <AppIcon name="chevron-forward" size={16}
                color={colors.purple} />
            </Pressable>
          </>) : null}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`See pic ${index + 1} bigger`}
            hitSlop={6}
            onPress={() => setZoomPhoto(photo.url)}
            style={styles.tileControl}>
            <AppIcon name="expand-outline" size={16}
              color={colors.purple} />
          </Pressable>
          {!readOnly && photo.can_delete ? (
            <Pressable
              disabled={Boolean(busy)}
              accessibilityRole="button"
              accessibilityLabel={`Delete pic ${index + 1} everywhere`}
              hitSlop={6}
              onPress={() => void deletePhoto(photo)}
              style={styles.tileControl}>
              <AppIcon name="trash-outline" size={16}
                color={colors.danger} />
            </Pressable>
          ) : null}
        </View>
      </View>
    );
  };

  return (
    <View style={styles.editor}>
      {post.shelter_name || post.date || post.family_name ? (
        <Text style={typography.small}>
          {[post.shelter_name,
            post.date ? formatDate(post.date) : null,
            post.family_name].filter(Boolean).join(' · ')}
        </Text>
      ) : null}

      {readOnly ? (
        <Notice message={post.completed
          ? 'Posted — this thank-you post is completed and '
            + 'read-only. The message and pics below are the record '
            + 'of what was posted.'
          : 'This Signup is cancelled, so its thank-you post is '
            + 'read-only.'} />
      ) : !ready ? (
        <>
          <Notice message={stage === 'waiting_for_pics'
            ? 'Needs pics / details before posting. You can prepare '
              + 'the message and pics here; sharing and marking '
              + 'completed open once the Signup is ready for post.'
            : 'Not ready for post yet. You can prepare the message '
              + 'and pics here; sharing and marking completed open '
              + 'once the Signup is ready for post.'} />
          {stage === 'waiting_for_pics' ? (
            <TextLink title="See needs pics/details"
              onPress={() => navigation.navigate('RecognitionQueue', {
                shiftId, tab: 'waiting' })} />
          ) : null}
        </>
      ) : null}

      <Text style={typography.heading}>
        Pics for this post
        {readOnly ? '' : ' — tap to include, number = order'}
      </Text>
      {post.photos.length ? (
        <View style={styles.grid}>{post.photos.map(tile)}</View>
      ) : (
        <Text style={typography.body}>
          No pics on this Signup yet.
          {readOnly ? '' : ' Add pics below, or post the message '
            + 'on its own.'}
        </Text>
      )}
      <Text style={typography.small}>
        {selectedIds.length} of {post.photos.length} selected
        {selectedIds.length ? ' · first pic is the cover' : ''}
        {readOnly ? '' : ' · a pic left out stays on the Signup '
          + 'and Feed; trash deletes it everywhere and asks first; '
          + 'a no-consent pic can never be selected.'}
      </Text>
      {!readOnly ? (
        <Button title="Add pics" variant="secondary" icon="images-outline"
          disabled={Boolean(busy)}
          onPress={() => navigation.navigate('PhotoUpload', {
            shiftId, returnToPost: true })} />
      ) : null}

      {needsName ? (<>
        <Notice tone="error"
          message="Host family name is still a placeholder. Add the real name before posting." />
        <TextField required label="Host family name"
          value={familyNameInput} onChangeText={setFamilyNameInput}
          placeholder="e.g. Sharma family" editable={!busy} />
        <Button title="Use this name in the message" variant="secondary"
          loading={busy === 'name'} disabled={Boolean(busy)}
          onPress={() => void applyFamilyName()} />
      </>) : null}

      <View style={styles.messageHead}>
        <Text style={typography.heading}>Message</Text>
        {!readOnly && (dirty || editorName || post.details_changed) ? (
          <TextLink title="Reset to auto caption" disabled={Boolean(busy)}
            onPress={() => void resetToAuto()} />
        ) : null}
      </View>
      {post.details_changed && !readOnly ? (
        <Notice message={'Signup details changed since this message '
          + 'was edited. Check it against the new details, or reset '
          + 'to the auto caption.'} />
      ) : null}
      {readOnly ? (
        <Text selectable style={typography.body}>{caption}</Text>
      ) : (
        <TextField required label="Thank-you message" value={caption}
          onChangeText={(value) => {
            setCaption(value); setNotice(undefined);
          }}
          multiline numberOfLines={8} editable={!busy}
          accessibilityLabel="Thank-you message, required"
          hint="Saved with this Signup. Share and mark completed use this exact text." />
      )}
      {editedLine ? (
        <Text style={[typography.small, { color: colors.success }]}>
          {dirty ? 'Unsaved changes · ' : 'Saved draft · '}{editedLine}
        </Text>
      ) : dirty && !readOnly ? (
        <Text style={typography.small}>
          Unsaved changes — save the draft so other organizers see them.
        </Text>
      ) : null}

      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}

      {fallbackPhotos.length ? (
        <View style={styles.fallback}>
          <Text style={typography.bodyStrong}>
            Save the selected pics, in post order:
          </Text>
          {fallbackPhotos.map((photo, index) => (
            <TextLink key={String(photo.id)}
              title={`Open pic ${index + 1} to save`}
              onPress={() => void Linking.openURL(photo.url)
                .catch(() => setError(
                  'That pic could not be opened.'))} />
          ))}
        </View>
      ) : null}

      {!readOnly ? (
        <Button title={dirty ? 'Save draft' : 'Draft saved'}
          variant="secondary" loading={busy === 'save'}
          disabled={Boolean(busy) || !dirty}
          onPress={() => void saveDraft()} />
      ) : null}
      <Button title="Share caption + pics" variant="secondary"
        icon="share-outline" loading={busy === 'share'}
        disabled={Boolean(busy) || (!ready && !post.completed)}
        onPress={() => void share()} />
      {!ready && !post.completed ? (
        <Text style={typography.small}>
          Sharing opens once this Signup is ready for post.
        </Text>
      ) : null}
      {ready ? (
        <Button title="Posted — mark completed" icon="checkmark-circle-outline"
          loading={busy === 'complete'} disabled={Boolean(busy)}
          onPress={() => void markCompleted()} />
      ) : null}

      <Modal visible={Boolean(zoomPhoto)} transparent
        onRequestClose={() => setZoomPhoto(undefined)}>
        <Pressable accessibilityRole="button"
          accessibilityLabel="Close enlarged pic"
          accessibilityViewIsModal
          style={styles.zoomBackdrop}
          onPress={() => setZoomPhoto(undefined)}>
          {zoomPhoto ? (
            <Image source={{ uri: zoomPhoto }} style={styles.zoomImage}
              resizeMode="contain"
              accessibilityLabel="Service pic enlarged" />
          ) : null}
          <Text style={styles.zoomHint}>Tap anywhere to close</Text>
        </Pressable>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  editor: { gap: spacing.sm },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  tile: { flexBasis: '31%', flexGrow: 1, maxWidth: '32%', gap: 4 },
  tileImageWrap: {
    aspectRatio: 1, borderRadius: radius.md, overflow: 'hidden',
    borderWidth: 2, borderColor: 'transparent',
    backgroundColor: colors.purpleTint,
  },
  tileSelected: { borderColor: colors.purple },
  tileLocked: { opacity: 0.75 },
  tileImage: { width: '100%', height: '100%' },
  pressed: { opacity: 0.75 },
  orderBadge: {
    position: 'absolute', top: 6, right: 6, width: 28, height: 28,
    borderRadius: 14, backgroundColor: colors.purple,
    alignItems: 'center', justifyContent: 'center',
  },
  orderBadgeEmpty: {
    backgroundColor: colors.surface, borderWidth: 1.5,
    borderColor: colors.muted,
  },
  orderBadgeText: {
    color: '#FFFFFF', fontFamily: fonts.bold, fontSize: 14,
  },
  lockBadge: {
    position: 'absolute', top: 6, right: 6, flexDirection: 'row',
    alignItems: 'center', gap: 3, borderRadius: radius.pill,
    backgroundColor: colors.danger, paddingHorizontal: 7,
    paddingVertical: 3,
  },
  lockBadgeText: {
    color: '#FFFFFF', fontFamily: fonts.bold, fontSize: 10,
    letterSpacing: 0.5,
  },
  coverBadge: {
    position: 'absolute', top: 6, left: 6, borderRadius: radius.pill,
    backgroundColor: colors.goldBright, paddingHorizontal: 7,
    paddingVertical: 3,
  },
  coverBadgeText: {
    color: colors.purpleDeep, fontFamily: fonts.bold, fontSize: 11,
  },
  lockedLabel: {
    position: 'absolute', left: 0, right: 0, bottom: 0,
    backgroundColor: colors.dangerTint, paddingHorizontal: 6,
    paddingVertical: 3,
  },
  lockedLabelText: {
    color: colors.danger, fontFamily: fonts.semibold, fontSize: 11,
  },
  tileControls: {
    flexDirection: 'row', justifyContent: 'flex-end', gap: 2,
    minHeight: 32,
  },
  tileControl: {
    width: 36, height: 32, alignItems: 'center',
    justifyContent: 'center', borderRadius: radius.sm,
    backgroundColor: colors.surface, borderWidth: 1,
    borderColor: colors.hairline,
  },
  tileControlDisabled: { opacity: 0.35 },
  messageHead: {
    flexDirection: 'row', alignItems: 'center',
    justifyContent: 'space-between', gap: spacing.sm,
  },
  fallback: { gap: spacing.xs },
  zoomBackdrop: {
    flex: 1, backgroundColor: 'rgba(0,0,0,0.9)',
    alignItems: 'center', justifyContent: 'center', padding: 16,
  },
  zoomImage: { width: '100%', height: '80%' },
  zoomHint: { color: '#FFFFFF', marginTop: 12 },
});
