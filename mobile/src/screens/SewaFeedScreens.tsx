import React, {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  FeedComment, FeedEvent, FeedPerson, Id,
} from '../api/types';
import {
  FeedCard, FeedCommentRow, PlainAvatar, useFeedLayout,
} from '../components/SewaFeed';
import {
  Button, Card, EmptyState, ErrorState, Loading, Notice, Screen,
  confirmAction,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, radius } from '../theme';
import { feedPersonName, mergeFeedPage } from '../utils/feedLogic';
import { FamilyLink } from '../components/EntityLinks';

type Nav = NativeStackNavigationProp<MainStackParamList>;

const personKey = (p: FeedPerson) =>
  `${p.name ?? ''}|${p.family_name ?? ''}|${p.avatar_url ?? ''}`;

/** One Sewa Feed post: the card, everyone who hearted it, and the
 * full comment thread with its composer. Hearts and comments each
 * page by cursor; scrolling to the bottom pages comments first,
 * then hearts, and each list also has its own Load more button. */
export function SewaFeedDetailScreen({ route }: {
  route: { params: {
    eventId: Id; programSlug?: string; focusComposer?: boolean;
  } };
}) {
  const navigation = useNavigation<Nav>();
  const layout = useFeedLayout();
  const { currentProgram } = useAuth();
  // The slug the post was opened from wins over the current
  // program, so switching programs behind this screen cannot
  // silently retarget its hearts/comments.
  const slug = route.params.programSlug ?? currentProgram?.slug;
  const eventId = route.params.eventId;
  const [event, setEvent] = useState<FeedEvent | undefined>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | undefined>();
  const [hearts, setHearts] = useState<FeedPerson[]>([]);
  const [heartsCursor, setHeartsCursor] = useState<string | null>(null);
  const [heartsError, setHeartsError] = useState<string | undefined>();
  const [comments, setComments] = useState<FeedComment[]>([]);
  const [commentsCursor, setCommentsCursor] =
    useState<string | null>(null);
  const [commentsError, setCommentsError] =
    useState<string | undefined>();
  const [loadingMore, setLoadingMore] = useState<
    'hearts' | 'comments' | undefined>();
  const [draft, setDraft] = useState('');
  const [posting, setPosting] = useState(false);
  const [postError, setPostError] = useState<string | undefined>();
  const seq = useRef(0);
  const busyMore = useRef(false);
  const composerRef = useRef<TextInput>(null);

  const load = useCallback(async () => {
    if (!slug) return;
    const mySeq = ++seq.current;
    setLoading(true); setError(undefined);
    try {
      const [fresh, heartsPage, commentsPage] = await Promise.allSettled([
        api.feedEvent(slug, eventId),
        api.feedHearts(slug, eventId),
        api.feedComments(slug, eventId),
      ]);
      if (seq.current !== mySeq) return;
      if (fresh.status === 'rejected') throw fresh.reason;
      setEvent(fresh.value);
      // Hearts/comments failing must not blank the post itself.
      if (heartsPage.status === 'fulfilled') {
        setHearts(heartsPage.value.results);
        setHeartsCursor(heartsPage.value.next_cursor);
        setHeartsError(undefined);
      } else {
        setHeartsError(heartsPage.reason instanceof Error
          ? heartsPage.reason.message : 'Could not load hearts.');
      }
      if (commentsPage.status === 'fulfilled') {
        setComments(mergeFeedPage([], commentsPage.value.results));
        setCommentsCursor(commentsPage.value.next_cursor);
        setCommentsError(undefined);
      } else {
        setCommentsError(commentsPage.reason instanceof Error
          ? commentsPage.reason.message : 'Could not load comments.');
      }
    } catch (e) {
      if (seq.current !== mySeq) return;
      setError(e instanceof Error ? e.message
        : 'Could not load this post.');
    } finally {
      if (seq.current === mySeq) setLoading(false);
    }
  }, [slug, eventId]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (route.params.focusComposer && event?.can_comment) {
      const timer = setTimeout(() => composerRef.current?.focus(), 350);
      return () => clearTimeout(timer);
    }
    return undefined;
  }, [route.params.focusComposer, event?.can_comment]);

  const loadMoreHearts = useCallback(async (manual = false) => {
    if (!slug || busyMore.current || !heartsCursor) return;
    if (heartsError && !manual) return;
    busyMore.current = true; setLoadingMore('hearts');
    setHeartsError(undefined);
    try {
      const page = await api.feedHearts(slug, eventId, heartsCursor);
      setHearts((prev) => {
        const seen = new Set(prev.map(personKey));
        return [...prev,
          ...page.results.filter((p) => !seen.has(personKey(p)))];
      });
      setHeartsCursor(page.next_cursor);
    } catch (e) {
      setHeartsError(e instanceof Error ? e.message
        : 'Could not load more hearts.');
    } finally {
      busyMore.current = false; setLoadingMore(undefined);
    }
  }, [slug, eventId, heartsCursor, heartsError]);

  const loadMoreComments = useCallback(async (manual = false) => {
    if (!slug || busyMore.current || !commentsCursor) return;
    if (commentsError && !manual) return;
    busyMore.current = true; setLoadingMore('comments');
    setCommentsError(undefined);
    try {
      const page = await api.feedComments(slug, eventId, commentsCursor);
      setComments((prev) => mergeFeedPage(prev, page.results));
      setCommentsCursor(page.next_cursor);
    } catch (e) {
      setCommentsError(e instanceof Error ? e.message
        : 'Could not load more comments.');
    } finally {
      busyMore.current = false; setLoadingMore(undefined);
    }
  }, [slug, eventId, commentsCursor, commentsError]);

  const postComment = async () => {
    const body = draft.trim();
    if (!slug || !event || !body || posting) return;
    setPosting(true); setPostError(undefined);
    try {
      const comment = await api.addFeedComment(slug, eventId, body);
      setDraft('');
      if (comment && comment.id !== undefined && comment.body) {
        setComments((prev) => mergeFeedPage(prev, [comment]));
        setEvent({
          ...event,
          comment_count: event.comment_count + 1,
          comments_preview: [...event.comments_preview, comment]
            .slice(-3),
        });
      } else {
        await load();
      }
    } catch (e) {
      setPostError(e instanceof Error ? e.message
        : 'Could not post your comment. Please try again.');
    } finally { setPosting(false); }
  };

  const deleteComment = async (comment: FeedComment) => {
    if (!slug || !event) return;
    const ok = await confirmAction('Delete this comment?',
      'This cannot be undone.', 'Delete comment');
    if (!ok) return;
    setPostError(undefined);
    try {
      await api.deleteFeedComment(slug, eventId, comment.id);
      setComments((prev) => prev.filter(
        (c) => String(c.id) !== String(comment.id)));
      setEvent({
        ...event,
        comment_count: Math.max(0, event.comment_count - 1),
        comments_preview: event.comments_preview.filter(
          (c) => String(c.id) !== String(comment.id)),
      });
    } catch (e) {
      setPostError(e instanceof Error ? e.message
        : 'Could not delete that comment. Please try again.');
    }
  };

  if (!slug) {
    return (
      <Screen>
        <EmptyState title="Choose where you serve first"
          message="Pick your group, then open this post again."
          actionTitle="Choose where you serve"
          onAction={() => navigation.navigate('ProgramSelect')} />
      </Screen>
    );
  }
  return (
    <Screen onRefresh={() => void load()} refreshing={loading}
      onEndReached={() => {
        if (commentsCursor) void loadMoreComments();
        else if (heartsCursor) void loadMoreHearts();
      }}>
      {loading && !event ? <Loading />
        : error && !event ? (
          <ErrorState message={error} onRetry={() => void load()} />
        )
        : event ? (<>
          <FeedCard slug={slug} event={event} detail
            onChange={setEvent}
            onHeartSettled={() => {
              void api.feedHearts(slug, eventId).then((page) => {
                setHearts(page.results);
                setHeartsCursor(page.next_cursor);
              }).catch(() => { /* list refresh is best-effort */ });
            }}
            onRemoved={() => navigation.goBack()} />
          <Text accessibilityRole="header" style={{
            fontFamily: fonts.bold, color: colors.text,
            fontSize: layout.title,
          }}>
            Hearts ({event.heart_count})
          </Text>
          <Card>
            {hearts.length === 0 ? (
              <Text style={{ fontFamily: fonts.regular,
                color: colors.muted, fontSize: layout.body }}>
                No hearts yet. Be the first to heart this post.
              </Text>
            ) : hearts.map((person, i) => (
              <View key={`${personKey(person)}-${i}`}
                style={{ flexDirection: 'row', alignItems: 'center',
                  gap: layout.gap, minHeight: layout.tap }}>
                <PlainAvatar person={person} size={layout.smallAvatar} />
                <Text style={{ flex: 1, fontFamily: fonts.semibold,
                  color: colors.text, fontSize: layout.body }}>
                  {feedPersonName(person)}
                  {person.name && person.family_name
                    && person.name !== person.family_name
                    ? <Text style={{ fontFamily: fonts.regular,
                        color: colors.muted }}>
                        {'  '}{person.family_name}
                      </Text>
                    : null}
                </Text>
              </View>
            ))}
            {heartsError ? (
              <Notice message={heartsError} tone="error" />
            ) : null}
            {heartsCursor ? (
              <Button variant="secondary"
                loading={loadingMore === 'hearts'}
                title={heartsError
                  ? 'Try loading more hearts again'
                  : 'Load more hearts'}
                onPress={() => void loadMoreHearts(true)} />
            ) : null}
          </Card>
          <Text accessibilityRole="header" style={{
            fontFamily: fonts.bold, color: colors.text,
            fontSize: layout.title,
          }}>
            Comments ({event.comment_count})
          </Text>
          <Card>
            {comments.length === 0 ? (
              <Text style={{ fontFamily: fonts.regular,
                color: colors.muted, fontSize: layout.body }}>
                No comments yet.
                {event.can_comment ? ' Say something kind.' : ''}
              </Text>
            ) : (
              <View style={{ gap: layout.gap * 1.5 }}>
                {comments.map((comment) => (
                  <FeedCommentRow key={String(comment.id)}
                    comment={comment} layout={layout}
                    onDelete={(c) => void deleteComment(c)} />
                ))}
              </View>
            )}
            {commentsError ? (
              <Notice message={commentsError} tone="error" />
            ) : null}
            {commentsCursor ? (
              <Button variant="secondary"
                loading={loadingMore === 'comments'}
                title={commentsError
                  ? 'Try loading more comments again'
                  : 'Load more comments'}
                onPress={() => void loadMoreComments(true)} />
            ) : null}
          </Card>
          {event.can_comment ? (
            <Card>
              <Text style={{ fontFamily: fonts.bold,
                color: colors.text, fontSize: layout.body }}>
                Add a comment
              </Text>
              <TextInput ref={composerRef} value={draft}
                onChangeText={setDraft} multiline
                placeholder="Say something kind"
                accessibilityLabel="Add a comment"
                placeholderTextColor={colors.muted}
                style={{
                  minHeight: layout.tap * 1.6,
                  borderWidth: 1, borderColor: colors.hairline,
                  borderRadius: radius.md, padding: layout.gap,
                  backgroundColor: colors.inputFill,
                  fontFamily: fonts.regular, color: colors.text,
                  fontSize: layout.body, textAlignVertical: 'top',
                }} />
              {postError ? (
                <Notice message={postError} tone="error" />
              ) : null}
              <Pressable accessibilityRole="button"
                accessibilityLabel="Post comment"
                accessibilityState={{
                  disabled: !draft.trim() || posting, busy: posting,
                }}
                disabled={!draft.trim() || posting}
                onPress={() => void postComment()}
                style={({ pressed }) => [{
                  minHeight: layout.tap, borderRadius: radius.md,
                  alignItems: 'center', justifyContent: 'center',
                  backgroundColor: colors.purple,
                  opacity: !draft.trim() || posting ? 0.5 : 1,
                }, pressed && { opacity: 0.8 }]}>
                <Text style={{ fontFamily: fonts.bold, color: '#FFFFFF',
                  fontSize: layout.body }}>
                  {posting ? 'Posting…' : 'Post comment'}
                </Text>
              </Pressable>
            </Card>
          ) : postError ? (
            <Notice message={postError} tone="error" />
          ) : null}
        </>) : null}
    </Screen>
  );
}
