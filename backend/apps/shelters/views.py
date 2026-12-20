from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator

from .models import Shelter
from .serializers import PublicShelterSerializer, ShelterSerializer


class ShelterListCreateView(APIView):
    serializer_class = ShelterSerializer  # for OpenAPI schema
    """GET shelters/ (public list for signup) ; POST = add-new-shelter (coordinator)."""

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [IsAuthenticated()]

    @extend_schema(operation_id="shelters_list")
    def get(self, request):
        shelters = Shelter.objects.filter(is_active=True)
        serializer = (ShelterSerializer if is_coordinator(request.user)
                      else PublicShelterSerializer)
        return Response(serializer(shelters, many=True).data)

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Only a coordinator can add a shelter."}, status=403)
        serializer = ShelterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ShelterDetailView(APIView):
    serializer_class = ShelterSerializer  # for OpenAPI schema
    permission_classes = [AllowAny]

    @extend_schema(operation_id="shelters_retrieve")
    def get(self, request, shelter_id):
        shelter = get_object_or_404(Shelter, pk=shelter_id)
        serializer = (ShelterSerializer if is_coordinator(request.user)
                      else PublicShelterSerializer)
        return Response(serializer(shelter).data)
