"""Sewa Feed API: program activity timeline, hearts, comments.

Access: authenticated + an actual role in the named program
(volunteer membership, coordinator, supervisor, or global admin).
No default-program fallback; cross-program and unknown slugs are
404. Blocked numbers/families are read-only (403 on writes).
Organizers, the Signup host, and people/families in an activity
may delete its card; authors may delete their own comment.
"""
import re

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import feed
from .models import FeedComment, FeedEvent, FeedHeart

BLOCKED_DETAIL = (
    "This number is blocked from signups, so the feed is read-only. "
    "Please contact an organizer.")
_CONTACT_RE = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+"
    r"|(?:\+?1[\s().-]*)?(?:\d[\s().-]*){10,}"
    r"|https?://|www\.", re.IGNORECASE)


class _FeedBase(APIView):
    permission_classes = [IsAuthenticated]

    def ctx(self, slug):
        return feed.feed_context(self.request.user, slug)

    def blocked_response(self, ctx):
        if ctx["blocked"]:
            return Response(
                {"detail": BLOCKED_DETAIL, "code": "number_blocked"},
                status=403)
        return None

    def event(self, ctx, event_id, include_hidden=False):
        qs = feed.feed_queryset(ctx["program"],
                                show_test=ctx.get("show_test", False))
        if include_hidden:
            qs = (FeedEvent.objects.filter(program=ctx["program"])
                  .exclude(kind="signup_created")
                  .select_related("shift__shelter", "actor_family",
                                  "actor_user")
                  .prefetch_related(
                      "shift__linked_shifts__shelter",
                      "actor_family__members__user", "photos"))
        return get_object_or_404(qs, pk=event_id)

    def page(self, request, qs, field, descending=True):
        try:
            page_size = feed.parse_page_size(request)
            rows, next_cursor = feed.keyset_page(
                qs, request.query_params.get("cursor") or "",
                page_size, field, descending=descending)
        except ValueError as exc:
            return None, None, Response(
                {"detail": str(exc)}, status=400)
        return rows, next_cursor, None


class FeedListView(_FeedBase):
    """GET programs/<slug>/feed/?cursor=&page_size=
    -> {results, next_cursor}, newest activity first."""

    def get(self, request, slug):
        ctx = self.ctx(slug)
        # Lazy, idempotent backfill so Home has a timeline on the
        # very first fetch; a no-op once any card exists.
        feed.backfill_feed(ctx["program"])
        qs = feed.feed_queryset(
            ctx["program"], show_test=ctx.get("show_test", False))
        # Signup Feed (Kamal, Jan 1 2027): ?shift=<id> scopes to
        # one Signup. Events are stored on the primary, so a
        # linked shelter id resolves to its primary; an unknown
        # or other-program id is an empty page, never a leak.
        shift_param = request.query_params.get("shift")
        if shift_param:
            from . import services
            from .models import Shift
            try:
                shift = Shift.objects.filter(
                    pk=shift_param,
                    shelter__program=ctx["program"]).first()
            except Exception:  # bad UUID shape
                shift = None
            qs = (qs.filter(shift=services.primary_of(shift))
                  if shift is not None else qs.none())
        rows, next_cursor, err = self.page(
            request, qs, "last_activity_at")
        if err:
            return err
        return Response({
            "results": feed.event_payloads(rows, ctx),
            "next_cursor": next_cursor,
        })


class FeedDetailView(_FeedBase):
    """GET/DELETE programs/<slug>/feed/<id>/.

    Delete is a soft delete (hidden for everyone) so lazy backfill
    cannot resurrect the card. Organizer, Signup host, and the
    person/family in the activity may delete; blocked is read-only.
    """

    def get(self, request, slug, event_id):
        ctx = self.ctx(slug)
        event = self.event(ctx, event_id)
        return Response(feed.event_payloads([event], ctx)[0])

    def delete(self, request, slug, event_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        event = self.event(ctx, event_id, include_hidden=True)
        if not feed.can_delete_event(event, ctx):
            return Response(
                {"detail": "Only an organizer, the Signup host, or "
                           "someone in this activity can delete "
                           "this post."}, status=403)
        if event.hidden_at is None:
            event.hidden_at = timezone.now()
            event.hidden_by = request.user
            event.save(update_fields=[
                "hidden_at", "hidden_by", "updated_at"])
        return Response(status=204)


class FeedHeartView(_FeedBase):
    """PUT/DELETE programs/<slug>/feed/<id>/heart/ (idempotent).
    Returns the updated card."""

    def put(self, request, slug, event_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        event = self.event(ctx, event_id)
        FeedHeart.objects.get_or_create(
            event=event, user=request.user,
            defaults={"family": ctx["family"]})
        return Response(feed.event_payloads([event], ctx)[0])

    def delete(self, request, slug, event_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        event = self.event(ctx, event_id)
        FeedHeart.objects.filter(
            event=event, user=request.user).delete()
        return Response(feed.event_payloads([event], ctx)[0])


class FeedHeartsView(_FeedBase):
    """GET programs/<slug>/feed/<id>/hearts/?cursor=
    -> {results: [{name, family_name, avatar_url}], next_cursor}"""

    def get(self, request, slug, event_id):
        ctx = self.ctx(slug)
        event = self.event(ctx, event_id)
        qs = (FeedHeart.objects.filter(event=event)
              .select_related("user", "family"))
        if not ctx.get("show_test"):
            qs = qs.exclude(family__is_demo=True)
        rows, next_cursor, err = self.page(request, qs, "created_at")
        if err:
            return err
        return Response({
            "results": [
                feed._person_payload(h.user, h.family,
                                     fallback="Volunteer")
                for h in rows],
            "next_cursor": next_cursor,
        })


class FeedCommentsView(_FeedBase):
    """GET/POST programs/<slug>/feed/<id>/comments/?cursor=
    GET -> {results, next_cursor} oldest first; POST {body} -> 201
    comment. Contact details / links are refused in comments."""

    def get(self, request, slug, event_id):
        ctx = self.ctx(slug)
        event = self.event(ctx, event_id)
        qs = (FeedComment.objects.filter(
            event=event, deleted_at__isnull=True)
            .select_related("author_user", "author_family"))
        if not ctx.get("show_test"):
            qs = qs.exclude(author_family__is_demo=True)
        rows, next_cursor, err = self.page(
            request, qs, "created_at", descending=False)
        if err:
            return err
        cache = {}
        return Response({
            "results": [feed.comment_payload(c, ctx, cache)
                        for c in rows],
            "next_cursor": next_cursor,
        })

    def post(self, request, slug, event_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        event = self.event(ctx, event_id)
        body = " ".join(str(request.data.get("body") or "").split())
        if not body:
            return Response(
                {"detail": "Write a comment first."}, status=400)
        if len(body) > 1000:
            return Response(
                {"detail": "Comments can be up to 1000 characters."},
                status=400)
        if _CONTACT_RE.search(body):
            return Response(
                {"detail": "Comments cannot include phone numbers, "
                           "email addresses, or links."},
                status=400)
        comment = FeedComment.objects.create(
            event=event, author_user=request.user,
            author_family=ctx["family"], body=body)
        return Response(feed.comment_payload(comment, ctx), status=201)


class FeedCommentDeleteView(_FeedBase):
    """DELETE programs/<slug>/feed/<id>/comments/<comment_id>/
    Author or organizer only."""

    def delete(self, request, slug, event_id, comment_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        event = self.event(ctx, event_id)
        comment = get_object_or_404(
            FeedComment, pk=comment_id, event=event,
            deleted_at__isnull=True)
        if not ctx["is_organizer"] \
                and comment.author_user_id != request.user.id:
            return Response(
                {"detail": "Only the comment author or an organizer "
                           "can delete this comment."}, status=403)
        comment.deleted_at = timezone.now()
        comment.deleted_by = request.user
        comment.save(update_fields=[
            "deleted_at", "deleted_by", "updated_at"])
        return Response(status=204)


class FeedHideView(_FeedBase):
    """POST programs/<slug>/feed/<id>/hide/ — organizer only.
    Hidden cards disappear for everyone; re-hiding is idempotent."""

    def post(self, request, slug, event_id):
        ctx = self.ctx(slug)
        err = self.blocked_response(ctx)
        if err:
            return err
        if not ctx["is_organizer"]:
            return Response(
                {"detail": "Organizer access required."}, status=403)
        event = self.event(ctx, event_id, include_hidden=True)
        if event.hidden_at is None:
            event.hidden_at = timezone.now()
            event.hidden_by = request.user
            event.save(update_fields=[
                "hidden_at", "hidden_by", "updated_at"])
        return Response({"id": str(event.id), "hidden": True})
