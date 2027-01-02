import React, {
  forwardRef, useCallback, useEffect, useImperativeHandle, useRef,
  useState,
} from 'react';
import {
  Image, PixelRatio, Pressable, ScrollView, Text, View,
  useWindowDimensions,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { FeedComment, FeedEvent, FeedPerson } from '../api/types';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, radius, typography } from '../theme';
import { formatDate } from '../utils/format';
import {
  feedPersonName, mergeFeedPage, relativeTime, toggleHeart,
} from '../utils/feedLogic';
import {
  AppIcon, Avatar, Button, Card, EmptyState, ErrorState, Loading,
  Notice, confirmAction,
} from './ui';
import { FamilyLink, ShelterLink } from './EntityLinks';
import { openSignup } from '../utils/openSignup';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Sizes derive from the screen (Kamal, Dec 25): percentages with
 * clamp guardrails only, system font scale capped. */
const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, v));
export function useFeedLayout() {
  const { width, height } = useWindowDimensions();
  const fontScale = Math.min(PixelRatio.getFontScale(), 1.3);
  const font = (v: number, lo: number, hi: number) =>
    clamp(v, lo, hi) * fontScale;
  return {
    gap: clamp(0.012 * height, 6, 12),
    title: font(0.023 * height, 16, 20),
    body: font(0.02 * height, 13.5, 16),
    small: font(0.017 * height, 11.5, 13.5),
    avatar: clamp(0.045 * height, 32, 42),
    smallAvatar: clamp(0.036 * height, 26, 34),
    photo: clamp(0.36 * width, 112, 190),
    tap: clamp(0.058 * height, 44, 52),
    icon: clamp(0.03 * height, 20, 26),
  };
}
export type FeedLayout = ReturnType<typeof useFeedLayout>;

/** Plain avatar for feed rows: the photo when there is one, else
 * initials. Never the animated character — a long timeline of
 * hearts/comments must stay cheap to render. */
export function PlainAvatar({ person, size }: {
  person: FeedPerson; size: number;
}) {
  const name = feedPersonName(person);
  if (person.avatar_url) {
    return (
      <Image source={{ uri: person.avatar_url }}
        style={{ width: size, height: size, borderRadius: size / 2 }}
        accessibilityLabel={`Profile picture of ${name}`} />
    );
  }
  return <Avatar name={name} size={size} />;
}

export function FeedCommentRow({ comment, layout, onDelete }: {
  comment: FeedComment; layout: FeedLayout;
  onDelete?: (comment: FeedComment) => void;
}) {
  const name = feedPersonName(comment.author);
  return (
    <View style={{ flexDirection: 'row', gap: layout.gap,
      alignItems: 'flex-start' }}>
      <View style={{ flex: 1, minWidth: 0, gap: layout.gap / 3 }}>
        <FamilyLink familyId={comment.author.family_id}
          name={name} avatarUrl={comment.author.avatar_url}
          size={layout.smallAvatar}
          subtitle={`${comment.author.is_organizer
            ? 'Organizer · ' : ''}${relativeTime(comment.created_at)}`}
          textStyle={{ fontFamily: fonts.semibold,
            color: colors.text, fontSize: layout.small }} />
        <Text style={{ fontFamily: fonts.regular, color: colors.text,
          fontSize: layout.body, lineHeight: layout.body * 1.4 }}>
          {comment.body}
        </Text>
      </View>
      {comment.can_delete && onDelete ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Delete comment by ${name}`}
          hitSlop={8} onPress={() => onDelete(comment)}
          style={({ pressed }) => [{
            width: layout.tap, height: layout.tap,
            alignItems: 'center', justifyContent: 'center',
          }, pressed && { opacity: 0.7 }]}>
          <AppIcon name="trash-outline" size={layout.icon}
            color={colors.danger} />
        </Pressable>
      ) : null}
    </View>
  );
}

const plural = (n: number, one: string, many: string) =>
  (n === 1 ? one : many);

/** One Sewa Feed card. The same card renders on Home and at the
 * top of the detail screen (detail hides the previews, which the
 * full hearts/comments lists below it replace). */
export const FeedCard = React.memo(function FeedCard({
  slug, event, onChange, onRemoved, detail = false, onHeartSettled,
}: {
  slug: string; event: FeedEvent;
  onChange: (event: FeedEvent) => void;
  onRemoved: (eventId: FeedEvent['id']) => void;
  detail?: boolean;
  /** Detail screen refetches its hearts list once a toggle settles
   * (success or rollback), so "who hearted" matches the count. */
  onHeartSettled?: () => void;
}) {
  const navigation = useNavigation<Nav>();
  const layout = useFeedLayout();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const actorName = event.actor?.family_name?.trim() || 'Sewa family';
  const openDetail = (focusComposer = false) => {
    if (!detail) {
      navigation.navigate('SewaFeedDetail', {
        eventId: event.id, programSlug: slug,
        ...(focusComposer ? { focusComposer: true } : {}),
      });
    }
  };
  const toggle = async () => {
    if (busy || !event.can_heart) return;
    const original = event;
    const optimistic = toggleHeart(event);
    setBusy(true); setError(undefined);
    onChange(optimistic);
    try {
      const result = optimistic.hearted_by_me
        ? await api.heartFeedEvent(slug, event.id)
        : await api.unheartFeedEvent(slug, event.id);
      if (result && 'headline' in result) {
        onChange(result as FeedEvent);
      } else if (result && 'heart_count' in result) {
        onChange({ ...optimistic, ...result });
      }
    } catch (e) {
      onChange(original);
      setError(e instanceof Error ? e.message
        : 'Could not save your heart. Please try again.');
    } finally { setBusy(false); onHeartSettled?.(); }
  };
  const deletePost = async () => {
    const ok = await confirmAction('Delete this post?',
      'It will be removed from the Sewa Feed for everyone, with its hearts and comments. This cannot be undone.',
      'Delete post');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      await api.deleteFeedEvent(slug, event.id);
      onRemoved(event.id);
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Could not delete this post. Please try again.');
      setBusy(false);
    }
  };
  const deletePreviewComment = async (comment: FeedComment) => {
    const ok = await confirmAction('Delete this comment?',
      'This cannot be undone.', 'Delete comment');
    if (!ok) return;
    setError(undefined);
    try {
      await api.deleteFeedComment(slug, event.id, comment.id);
      onChange({
        ...event,
        comment_count: Math.max(0, event.comment_count - 1),
        comments_preview: event.comments_preview.filter(
          (c) => String(c.id) !== String(comment.id)),
      });
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Could not delete that comment. Please try again.');
    }
  };
  const signup = event.signup;
  const heartNames = (event.hearts_preview ?? [])
    .map(feedPersonName).filter(Boolean);
  const moreHearts = Math.max(0, event.heart_count - heartNames.length);
  const actionStyle = ({ pressed }: { pressed: boolean }) => [{
    flexDirection: 'row' as const, alignItems: 'center' as const,
    gap: layout.gap / 2, minHeight: layout.tap,
    paddingHorizontal: layout.gap, borderRadius: radius.pill,
    backgroundColor: colors.purpleTint,
  }, pressed && { opacity: 0.7 }];
  const actionText = {
    fontFamily: fonts.semibold, color: colors.purple,
    fontSize: layout.body,
  };
  return (
    <Card>
      <View style={{ flexDirection: 'row', gap: layout.gap,
        alignItems: 'center' }}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <FamilyLink familyId={event.actor?.family_id}
            name={actorName} avatarUrl={event.actor?.avatar_url}
            size={layout.avatar}
            subtitle={relativeTime(event.created_at)}
            textStyle={{ fontFamily: fonts.bold, color: colors.text,
              fontSize: layout.body }} />
        </View>
        {event.can_delete ? (
          <Pressable accessibilityRole="button" disabled={busy}
            accessibilityLabel={`Delete post: ${event.headline}`}
            accessibilityState={{ disabled: busy }}
            onPress={() => void deletePost()}
            style={({ pressed }) => [{
              flexDirection: 'row', alignItems: 'center',
              gap: layout.gap / 3, minHeight: layout.tap,
              paddingHorizontal: layout.gap,
            }, pressed && { opacity: 0.7 }]}>
            <AppIcon name="trash-outline" size={layout.icon}
              color={colors.muted} />
            <Text style={{ fontFamily: fonts.semibold,
              color: colors.muted, fontSize: layout.small }}>Delete</Text>
          </Pressable>
        ) : null}
      </View>
      <Pressable accessibilityRole={detail ? 'text' : 'button'}
        accessibilityLabel={detail ? event.headline
          : `Open post: ${event.headline}`}
        disabled={detail} onPress={() => openDetail()}
        style={({ pressed }) => [{ gap: layout.gap / 2 },
          pressed && !detail && { opacity: 0.8 }]}>
        <Text style={{ fontFamily: fonts.bold, color: colors.text,
          fontSize: layout.title, lineHeight: layout.title * 1.3 }}>
          {event.headline}
        </Text>
        {event.detail ? (
          <Text style={{ fontFamily: fonts.regular, color: colors.text,
            fontSize: layout.body, lineHeight: layout.body * 1.45 }}>
            {event.detail}
          </Text>
        ) : null}
      </Pressable>
      {event.photos?.length ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: layout.gap }}>
          {event.photos.map((photo, i) => (
            <Image key={String(photo.id)} source={{ uri: photo.url }}
              style={{ width: layout.photo, height: layout.photo * 0.75,
                borderRadius: radius.md }}
              accessibilityLabel={`Photo ${i + 1} of ${
                event.photos.length}: ${event.headline}`} />
          ))}
        </ScrollView>
      ) : null}
      {signup ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`View Signup, ${formatDate(signup.date)}, ${
            [signup.shelter_name,
              ...(signup.linked_shelter_names ?? [])].join(' and ')}`}
          onPress={() => openSignup(
            navigation, signup.shift_id,
            /photo|pic/.test(event.kind) ? 'photos'
              : /menu/.test(event.kind) ? 'menu'
              : /suppl|contribut/.test(event.kind) ? 'supplies'
              : /deliver/.test(event.kind) ? 'delivery'
              : /thank|post/.test(event.kind) ? 'post'
              : /substitut/.test(event.kind) ? 'substitute'
              : /host|join|invite|people|role/.test(event.kind)
                ? 'people' : undefined)}
          style={({ pressed }) => [{
            flexDirection: 'row', alignItems: 'center',
            gap: layout.gap, minHeight: layout.tap,
            padding: layout.gap, borderRadius: radius.md,
            backgroundColor: colors.goldTint,
          }, pressed && { opacity: 0.8 }]}>
          <AppIcon name="calendar-outline" size={layout.icon}
            color={colors.maroon} />
          <Text style={{ flex: 1, fontFamily: fonts.semibold,
            color: colors.text, fontSize: layout.body }}>
            {formatDate(signup.date)} · {[
              signup.shelter_name,
              ...(signup.linked_shelter_names ?? []),
            ].join(' + ')}
            {signup.total_meals
              ? ` · ${signup.total_meals} meals` : ''}
          </Text>
          <Text style={{ fontFamily: fonts.bold, color: colors.purple,
            fontSize: layout.body }}>View Signup</Text>
        </Pressable>
      ) : null}
      {signup?.shelter_id ? (
        <ShelterLink shelterId={signup.shelter_id}
          name={signup.shelter_name}
          subtitle={(signup.linked_shelters ?? [])
            .map((s) => s.name).join(' + ') || undefined} />
      ) : null}
      {(signup?.linked_shelters ?? []).map((s) => (
        <ShelterLink key={s.id} shelterId={s.id} name={s.name} />
      ))}
      {error ? <Notice message={error} tone="error" /> : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap',
        gap: layout.gap }}>
        {event.can_heart ? (
          <Pressable accessibilityRole="button" disabled={busy}
            accessibilityLabel={event.hearted_by_me
              ? `Remove your heart. ${event.heart_count} ${
                plural(event.heart_count, 'heart', 'hearts')}`
              : `Heart this post. ${event.heart_count} ${
                plural(event.heart_count, 'heart', 'hearts')}`}
            accessibilityState={{
              selected: event.hearted_by_me, disabled: busy,
            }}
            onPress={() => void toggle()} style={actionStyle}>
            <AppIcon
              name={event.hearted_by_me ? 'heart' : 'heart-outline'}
              size={layout.icon}
              color={event.hearted_by_me ? colors.maroon : colors.purple} />
            <Text style={actionText}>{event.heart_count}</Text>
          </Pressable>
        ) : (
          <View accessibilityRole="text"
            accessibilityLabel={`${event.heart_count} ${
              plural(event.heart_count, 'heart', 'hearts')}`}
            style={{ flexDirection: 'row', alignItems: 'center',
              gap: layout.gap / 2, minHeight: layout.tap,
              paddingHorizontal: layout.gap }}>
            <AppIcon name="heart-outline" size={layout.icon}
              color={colors.muted} />
            <Text style={{ ...actionText, color: colors.muted }}>
              {event.heart_count}
            </Text>
          </View>
        )}
        <Pressable accessibilityRole="button"
          accessibilityLabel={detail
            ? `${event.comment_count} ${
              plural(event.comment_count, 'comment', 'comments')}`
            : `View ${event.comment_count} ${
              plural(event.comment_count, 'comment', 'comments')}`}
          disabled={detail} onPress={() => openDetail()}
          style={actionStyle}>
          <AppIcon name="chatbubble-outline" size={layout.icon}
            color={colors.purple} />
          <Text style={actionText}>{event.comment_count}</Text>
        </Pressable>
        {!detail && event.can_comment ? (
          <Pressable accessibilityRole="button"
            accessibilityLabel={`Add a comment on: ${event.headline}`}
            onPress={() => openDetail(true)} style={actionStyle}>
            <AppIcon name="create-outline" size={layout.icon}
              color={colors.purple} />
            <Text style={actionText}>Add comment</Text>
          </Pressable>
        ) : null}
      </View>
      {!detail && heartNames.length ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`See who hearted this post: ${
            heartNames.join(', ')}${moreHearts
              ? ` and ${moreHearts} more` : ''}`}
          onPress={() => openDetail()}
          style={({ pressed }) => [{
            flexDirection: 'row', alignItems: 'center',
            gap: layout.gap, minHeight: layout.tap,
          }, pressed && { opacity: 0.8 }]}>
          <View style={{ flexDirection: 'row' }}>
            {(event.hearts_preview ?? []).slice(0, 5).map((person, i) => (
              <View key={`${feedPersonName(person)}-${i}`}
                style={{
                  marginLeft: i === 0 ? 0 : -layout.smallAvatar * 0.32,
                  borderWidth: 2, borderColor: colors.surface,
                  borderRadius: layout.smallAvatar / 2 + 2,
                }}>
                <PlainAvatar person={person} size={layout.smallAvatar} />
              </View>
            ))}
          </View>
          <Text style={{ flex: 1, fontFamily: fonts.regular,
            color: colors.muted, fontSize: layout.small }}>
            {heartNames.join(', ')}
            {moreHearts ? ` and ${moreHearts} more` : ''}
          </Text>
        </Pressable>
      ) : null}
      {!detail && event.comments_preview?.length ? (
        <View style={{ gap: layout.gap }}>
          {event.comments_preview.map((comment) => (
            <FeedCommentRow key={String(comment.id)} comment={comment}
              layout={layout}
              onDelete={(c) => void deletePreviewComment(c)} />
          ))}
          {event.comment_count > event.comments_preview.length ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={`View all ${event.comment_count} comments`}
              onPress={() => openDetail()}
              style={({ pressed }) => [{
                minHeight: layout.tap, justifyContent: 'center',
              }, pressed && { opacity: 0.8 }]}>
              <Text style={{ fontFamily: fonts.semibold,
                color: colors.purple, fontSize: layout.body }}>
                View all {event.comment_count} comments
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </Card>
  );
});

export interface SewaFeedHandle {
  loadMore: () => void;
}

/** The Home Sewa Feed timeline. Home owns the scroll view, so it
 * forwards onEndReached here through the ref; the Load more button
 * is the same path for anyone who does not scroll-trigger it.
 * refreshKey bumps on pull-to-refresh and resets to page one. */
export const SewaFeed = forwardRef<SewaFeedHandle, {
  slug: string; refreshKey?: number;
  /** Signup Feed: only this Signup's events (Kamal, Jan 1 2027). */
  shiftId?: string | number; heading?: string; emptyText?: string;
}>(function SewaFeed({ slug, refreshKey = 0, shiftId, heading,
  emptyText }, ref) {
  const layout = useFeedLayout();
  const [events, setEvents] = useState<FeedEvent[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [moreError, setMoreError] = useState<string | undefined>();
  // Stale-program guard: every load carries a sequence number and
  // the slug it started for; a late answer for an old program (or
  // an older refresh) is dropped, never merged into the new list.
  const seq = useRef(0);
  const busy = useRef(false);
  const cursorRef = useRef<string | null>(null);
  const moreErrorRef = useRef<string | undefined>(undefined);
  cursorRef.current = cursor;
  moreErrorRef.current = moreError;

  const loadFirst = useCallback(async (mode: 'reset' | 'merge') => {
    const mySeq = ++seq.current;
    busy.current = true;
    if (mode === 'reset') {
      setEvents([]); setCursor(null); setLoading(true);
    }
    setError(undefined); setMoreError(undefined);
    try {
      const page = await api.feed(slug, null, shiftId ? 3 : 10, shiftId);
      if (seq.current !== mySeq) return;
      setEvents((prev) => {
        if (mode === 'reset') return mergeFeedPage([], page.results);
        // Back from a detail screen: fresh copies of page-one rows
        // win, older pages already loaded stay below them.
        const fresh = new Map(page.results.map(
          (e) => [String(e.id), e] as const));
        const updated = prev.map((e) => fresh.get(String(e.id)) ?? e);
        const known = new Set(prev.map((e) => String(e.id)));
        return [
          ...page.results.filter((e) => !known.has(String(e.id))),
          ...updated,
        ];
      });
      if (mode === 'reset') setCursor(page.next_cursor);
    } catch (e) {
      if (seq.current !== mySeq) return;
      // A failed background merge keeps the cards on screen.
      if (mode === 'reset') {
        setError(e instanceof Error ? e.message
          : 'Could not load the Sewa Feed.');
      }
    } finally {
      if (seq.current === mySeq) {
        busy.current = false;
        setLoading(false); setLoadingMore(false);
      }
    }
  }, [slug, shiftId]);

  const loadMore = useCallback(async (manual = false) => {
    // Auto (scroll) loads never retry a failed page in a loop;
    // the Load more button is the manual retry.
    if (busy.current || !cursorRef.current) return;
    if (moreErrorRef.current && !manual) return;
    const mySeq = ++seq.current;
    const pageCursor = cursorRef.current;
    busy.current = true;
    setLoadingMore(true); setMoreError(undefined);
    try {
      const page = await api.feed(slug, pageCursor, 10, shiftId);
      if (seq.current !== mySeq) return;
      setEvents((prev) => mergeFeedPage(prev, page.results));
      setCursor(page.next_cursor);
    } catch (e) {
      if (seq.current !== mySeq) return;
      setMoreError(e instanceof Error ? e.message
        : 'Could not load more posts.');
    } finally {
      if (seq.current === mySeq) {
        busy.current = false; setLoadingMore(false);
      }
    }
  }, [slug, shiftId]);

  useImperativeHandle(ref, () => ({
    loadMore: () => { void loadMore(false); },
  }), [loadMore]);

  // First load, program switch, and pull-to-refresh all reset.
  useEffect(() => { void loadFirst('reset'); }, [loadFirst, refreshKey]);
  // Returning from a post refreshes page one in place.
  const focusedOnce = useRef(false);
  useFocusEffect(useCallback(() => {
    if (!focusedOnce.current) {
      focusedOnce.current = true;
      return;
    }
    void loadFirst('merge');
  }, [loadFirst]));

  const onChange = useCallback((next: FeedEvent) => {
    setEvents((prev) => prev.map(
      (e) => (String(e.id) === String(next.id) ? next : e)));
  }, []);
  const onRemoved = useCallback((eventId: FeedEvent['id']) => {
    setEvents((prev) => prev.filter(
      (e) => String(e.id) !== String(eventId)));
  }, []);

  return (
    <>
      <Text accessibilityRole="header" style={{
        fontFamily: fonts.bold, color: colors.text,
        fontSize: layout.title, marginTop: layout.gap / 2,
      }}>{heading ?? 'Sewa Feed'}</Text>
      {loading ? <Loading />
        : error ? (
          <ErrorState message={error}
            onRetry={() => void loadFirst('reset')} />
        )
        : events.length === 0 ? (
          emptyText ? (
            <Text style={typography.small}>{emptyText}</Text>
          ) : (
          <EmptyState title="No Sewa Feed posts yet"
            message="When your Sewa family serves, hosts, delivers or shares pics, it will show up here." />)
        ) : (<>
          {events.map((event) => (
            <FeedCard key={String(event.id)} slug={slug} event={event}
              onChange={onChange} onRemoved={onRemoved} />
          ))}
          {moreError ? (
            <Notice message={moreError} tone="error" />
          ) : null}
          {cursor ? (
            <Button variant="secondary" loading={loadingMore}
              title={moreError ? 'Try loading more again' : 'Load more'}
              onPress={() => void loadMore(true)} />
          ) : (
            <View accessibilityRole="text"
              accessibilityLabel="You are all caught up"
              style={{ flexDirection: 'row', alignItems: 'center',
                justifyContent: 'center', gap: layout.gap / 2,
                minHeight: layout.tap }}>
              <AppIcon name="checkmark-circle-outline"
                size={layout.icon} color={colors.success} />
              <Text style={{ fontFamily: fonts.semibold,
                color: colors.muted, fontSize: layout.body }}>
                You&apos;re all caught up
              </Text>
            </View>
          )}
        </>)}
    </>
  );
});
