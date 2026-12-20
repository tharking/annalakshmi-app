"""URL routing. API contract is versioned under /api/v1/ (see README)."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.accounts.views import MeView, OTPRequestView, OTPVerifyView
from apps.core import views as web
from apps.families.views import (
    FamilyCreateView,
    FamilyMemberDetailView,
    FamilyMemberInviteView,
    FamilyMemberListCreateView,
    MemberConsentView,
    MyFamilyView,
)
from apps.imports.views import ImportApproveView, ImportCreateView, ImportPreviewView
from apps.recognition.views import AwardsView, RecognitionGenerateView, RecognitionListView
from apps.shelters.views import ShelterDetailView, ShelterListCreateView
from apps.shifts.views import (
    DeliveryRunStatusView,
    JoinRequestActionView,
    MenuListView,
    MyDeliveryRunsView,
    MyOffersView,
    OfferActionView,
    PartyJoinRequestView,
    PartyListCreateView,
    PhotoCreateView,
    ShiftGenerateView,
    ShiftListView,
    WaitlistView,
)

admin.site.site_header = "Annalakshmi — Sewa Seattle"
admin.site.site_title = "Annalakshmi admin"
admin.site.index_title = "Coordinator admin"

api = [
    path("auth/otp/request/", OTPRequestView.as_view(), name="otp-request"),
    path("auth/otp/verify/", OTPVerifyView.as_view(), name="otp-verify"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("families/", FamilyCreateView.as_view(), name="family-create"),
    path("families/me/", MyFamilyView.as_view(), name="family-me"),
    path("families/me/members/", FamilyMemberListCreateView.as_view(), name="member-create"),
    path("families/me/members/<uuid:member_id>/", FamilyMemberDetailView.as_view(),
         name="member-detail"),
    path("families/me/members/<uuid:member_id>/invite/",
         FamilyMemberInviteView.as_view(), name="member-invite"),
    path("families/me/members/<uuid:member_id>/consents/",
         MemberConsentView.as_view(), name="member-consents"),
    path("shelters/", ShelterListCreateView.as_view(), name="shelter-list"),
    path("shelters/<uuid:shelter_id>/", ShelterDetailView.as_view(), name="shelter-detail"),
    path("shifts/", ShiftListView.as_view(), name="shift-list"),
    path("shifts/generate/", ShiftGenerateView.as_view(), name="shift-generate"),
    path("offers/mine/", MyOffersView.as_view(), name="offers-mine"),
    path("offers/<uuid:offer_id>/accept/",
         OfferActionView.as_view(action="accept"), name="offer-accept"),
    path("offers/<uuid:offer_id>/decline/",
         OfferActionView.as_view(action="decline"), name="offer-decline"),
    path("offers/<uuid:offer_id>/choose-alternate/",
         OfferActionView.as_view(action="choose-alternate"), name="offer-choose-alternate"),
    path("offers/<uuid:offer_id>/request-replacement/",
         OfferActionView.as_view(action="replacement"), name="offer-replacement"),
    path("waitlist/", WaitlistView.as_view(), name="waitlist"),
    path("waitlist/mine/", WaitlistView.as_view(mine_only=True), name="waitlist-mine"),
    path("parties/", PartyListCreateView.as_view(), name="party-list"),
    path("parties/<uuid:party_id>/join-requests/", PartyJoinRequestView.as_view(),
         name="party-join"),
    path("join-requests/<uuid:join_id>/accept/",
         JoinRequestActionView.as_view(action="accept"), name="join-accept"),
    path("join-requests/<uuid:join_id>/decline/",
         JoinRequestActionView.as_view(action="decline"), name="join-decline"),
    path("menus/", MenuListView.as_view(), name="menu-list"),
    path("delivery-runs/mine/", MyDeliveryRunsView.as_view(), name="delivery-mine"),
    path("delivery-runs/<uuid:run_id>/status/", DeliveryRunStatusView.as_view(),
         name="delivery-status"),
    path("photos/", PhotoCreateView.as_view(), name="photo-create"),
    path("recognition/", RecognitionListView.as_view(), name="recognition-list"),
    path("recognition/generate/", RecognitionGenerateView.as_view(),
         name="recognition-generate"),
    path("awards/", AwardsView.as_view(), name="awards"),
    path("imports/", ImportCreateView.as_view(), name="import-create"),
    path("imports/<uuid:batch_id>/preview/", ImportPreviewView.as_view(),
         name="import-preview"),
    path("imports/<uuid:batch_id>/approve/", ImportApproveView.as_view(),
         name="import-approve"),
]

urlpatterns = [
    path("", web.dashboard, name="web-dashboard"),
    path("shelters/", web.shelter_list, name="web-shelters"),
    path("shelters/add/", web.shelter_add, name="web-shelter-add"),
    path("roster/", web.roster, name="web-roster"),
    path("families/", web.family_list, name="web-families"),
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    *[path(f"api/v1/{p.pattern}", p.callback, name=p.name) for p in api],
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
