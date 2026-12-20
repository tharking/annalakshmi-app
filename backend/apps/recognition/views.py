from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator
from apps.programs.models import Program, get_default_program
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_program,
    user_program_ids,
)
from apps.shelters.models import Shelter

from . import services
from .models import RecognitionPost
from .serializers import RecognitionPostSerializer


class RecognitionListView(APIView):
    serializer_class = RecognitionPostSerializer  # for OpenAPI schema
    """Published posts are public (they carry the signup link); drafts are
    coordinator-only."""

    permission_classes = [AllowAny]

    def get(self, request):
        qs = RecognitionPost.objects.select_related("family", "shelter", "program")
        if request.query_params.get("program"):
            qs = qs.filter(program__slug=request.query_params["program"])
        if is_coordinator(request.user):
            # Drafts: own shelter(s) for coordinators, whole program
            # for supervisors; published posts are public.
            from django.db.models import Q

            from apps.programs.permissions import (
                coordinator_shelter_ids,
                is_global_admin,
                supervised_program_ids,
            )

            if not is_global_admin(request.user):
                qs = qs.filter(
                    Q(status=RecognitionPost.Status.PUBLISHED)
                    | Q(shelter_id__in=coordinator_shelter_ids(request.user))
                    | Q(program_id__in=supervised_program_ids(request.user)))
        else:
            qs = qs.filter(status=RecognitionPost.Status.PUBLISHED)
        if request.query_params.get("shelter"):
            qs = qs.filter(shelter_id=request.query_params["shelter"])
        return Response(RecognitionPostSerializer(qs, many=True).data)


class RecognitionGenerateView(APIView):
    serializer_class = RecognitionPostSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        shelter = None
        shelter_id = request.data.get("shelter_id") or request.data.get("shelter")
        if shelter_id:
            shelter = get_object_or_404(
                Shelter.objects.select_related("program"), pk=shelter_id)
        program = shelter.program if shelter else None
        if program is None and request.data.get("program_slug"):
            program = get_object_or_404(Program, slug=request.data["program_slug"])
        if program is None:
            program = get_default_program()
        if not can_coordinate_program(request.user, program):
            return Response({"detail": "Not your program."}, status=403)
        # Always drafts: a post must be approved by the shelter
        # coordinator (or supervisor) before it can publish, so a
        # generate-time publish flag is deliberately ignored.
        posts = services.generate_recognition_posts(
            shelter=shelter, publish=False, program=program)
        return Response(RecognitionPostSerializer(posts, many=True).data, status=201)


class AwardsView(APIView):
    serializer_class = RecognitionPostSerializer  # for OpenAPI schema
    """GET awards/?shelter={id} — Platinum top 5, Gold next 10, rest Silver."""

    permission_classes = [AllowAny]

    def get(self, request):
        shelter = None
        program = None
        if request.query_params.get("shelter"):
            shelter = get_object_or_404(
                Shelter.objects.select_related("program"),
                pk=request.query_params["shelter"])
            program = shelter.program
        elif request.query_params.get("program"):
            program = get_object_or_404(
                Program, slug=request.query_params["program"])
        return Response({
            "shelter": shelter.name if shelter else None,
            "program": program.slug if program else None,
            "window": "rolling last 12 months",
            "awards": services.award_rankings(shelter=shelter, program=program),
        })


def _post_or_404(request, post_id):
    from django.http import Http404

    post = get_object_or_404(
        RecognitionPost.objects.select_related("shelter__program", "program"),
        pk=post_id)
    program = post.program or (post.shelter.program if post.shelter_id else None)
    if program is not None and not can_access_program(request.user, program):
        raise Http404("Recognition post not found.")
    return post, program


def _can_approve(request, post, program):
    """Shelter coordinator for own shelter; supervisor program-wide."""
    from apps.programs.permissions import can_coordinate_shelter, can_manage_program

    if program is not None and can_manage_program(request.user, program):
        return True
    return bool(post.shelter_id
                and can_coordinate_shelter(request.user, post.shelter))


class RecognitionQueueView(APIView):
    """GET recognition/queue/?shelter=&status=draft — approval queue:
    coordinator sees own shelter(s), supervisor the whole program."""

    serializer_class = RecognitionPostSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.programs.permissions import (
            can_manage_program,
            coordinator_shelter_ids,
            is_global_admin,
        )

        if not is_coordinator(request.user):
            return Response(
                {"detail": "Coordinator or supervisor access required."},
                status=403)
        qs = RecognitionPost.objects.select_related(
            "family", "shelter__program", "program").exclude(
            status=RecognitionPost.Status.PUBLISHED)
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("shelter"):
            shelter = get_object_or_404(
                Shelter.objects.select_related("program"),
                pk=request.query_params["shelter"])
            if not can_access_program(request.user, shelter.program):
                from django.http import Http404

                raise Http404("Shelter not found.")
            if not _can_approve(request, RecognitionPost(shelter=shelter),
                                shelter.program):
                return Response(
                    {"detail": "Not your shelter's approval queue."}, status=403)
            qs = qs.filter(shelter=shelter)
        elif not is_global_admin(request.user):
            from django.db.models import Q

            supervised = [pid for pid in user_program_ids(request.user) or []
                          if can_manage_program(
                              request.user,
                              _program_by_id(pid))]
            qs = qs.filter(
                Q(shelter_id__in=coordinator_shelter_ids(request.user))
                | Q(program_id__in=supervised))
        return Response(RecognitionPostSerializer(qs, many=True).data)


def _program_by_id(program_id):
    from apps.programs.models import Program

    return Program.objects.filter(pk=program_id).first()


class RecognitionDetailView(APIView):
    """PATCH recognition/{id}/ — coordinator/supervisor edits a draft
    (editing a rejected post returns it to draft)."""

    serializer_class = RecognitionPostSerializer
    permission_classes = [IsAuthenticated]

    def patch(self, request, post_id):
        post, program = _post_or_404(request, post_id)
        if not _can_approve(request, post, program):
            return Response(
                {"detail": "Only this shelter's coordinator or the program "
                           "supervisor can edit this post."}, status=403)
        if post.status == RecognitionPost.Status.PUBLISHED:
            return Response({"detail": "Published posts cannot be edited."},
                            status=409)
        data = {k: v for k, v in request.data.items()
                if k in ("title", "body", "signup_url")}
        serializer = RecognitionPostSerializer(post, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if post.status == RecognitionPost.Status.REJECTED:
            post.status = RecognitionPost.Status.DRAFT
            post.rejection_reason = ""
            post.rejected_by = None
            post.rejected_at = None
            post.save(update_fields=["status", "rejection_reason",
                                     "rejected_by", "rejected_at", "updated_at"])
        return Response(RecognitionPostSerializer(post).data)


class RecognitionActionView(APIView):
    """POST recognition/{id}/approve|reject|publish/."""

    serializer_class = RecognitionPostSerializer
    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, post_id):
        from django.utils import timezone

        post, program = _post_or_404(request, post_id)
        if not _can_approve(request, post, program):
            return Response(
                {"detail": "Only this shelter's coordinator or the program "
                           "supervisor can do that."}, status=403)
        if self.action == "approve":
            if post.status not in (RecognitionPost.Status.DRAFT,
                                   RecognitionPost.Status.REJECTED):
                return Response(
                    {"detail": f"Cannot approve a {post.status} post."},
                    status=409)
            post.status = RecognitionPost.Status.APPROVED
            post.approved_by = request.user
            post.approved_at = timezone.now()
            post.rejection_reason = ""
            post.save(update_fields=["status", "approved_by", "approved_at",
                                     "rejection_reason", "updated_at"])
            return Response(RecognitionPostSerializer(post).data)
        if self.action == "reject":
            if post.status == RecognitionPost.Status.PUBLISHED:
                return Response({"detail": "Already published."}, status=409)
            post.status = RecognitionPost.Status.REJECTED
            post.rejected_by = request.user
            post.rejected_at = timezone.now()
            post.rejection_reason = request.data.get("reason", "")
            post.save(update_fields=["status", "rejected_by", "rejected_at",
                                     "rejection_reason", "updated_at"])
            return Response(RecognitionPostSerializer(post).data)
        # publish: approved only; provider triple-safety still applies.
        if post.status != RecognitionPost.Status.APPROVED:
            return Response(
                {"detail": "Only an approved post can publish. Approve it "
                           "first (coordinator/supervisor)."}, status=409)
        channels = request.data.get("channels") or ("facebook", "instagram")
        results = services.publish_recognition_post(post, channels=tuple(channels))
        post.refresh_from_db()
        return Response({
            "post": RecognitionPostSerializer(post).data,
            "results": [{"channel": r.channel, "status": r.status,
                         "external_id": r.external_id, "error": r.error}
                        for r in results]})
