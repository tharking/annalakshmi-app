from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator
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
        qs = RecognitionPost.objects.select_related("family", "shelter")
        if not is_coordinator(request.user):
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
            shelter = get_object_or_404(Shelter, pk=shelter_id)
        posts = services.generate_recognition_posts(shelter=shelter, publish=False)
        if request.data.get("publish"):
            # Draft/manual by default: channels post only when social
            # posting is explicitly enabled + live in configuration.
            for post in posts:
                services.publish_recognition_post(post)
        return Response(RecognitionPostSerializer(posts, many=True).data, status=201)


class AwardsView(APIView):
    serializer_class = RecognitionPostSerializer  # for OpenAPI schema
    """GET awards/?shelter={id} — Platinum top 5, Gold next 10, rest Silver."""

    permission_classes = [AllowAny]

    def get(self, request):
        shelter = None
        if request.query_params.get("shelter"):
            shelter = get_object_or_404(Shelter, pk=request.query_params["shelter"])
        return Response({
            "shelter": shelter.name if shelter else None,
            "window": "rolling last 12 months",
            "awards": services.award_rankings(shelter=shelter),
        })
