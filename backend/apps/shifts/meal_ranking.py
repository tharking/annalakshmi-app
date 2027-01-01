"""How many meals each cooking family will make, ranked (#89)."""
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.core.utils import display_name
from apps.families.models import FamilyMember

from .models import ShiftOffer
from .role_views import shift_or_404
from .services import grouped_shifts, primary_of

COOKING_ROLES = [ShiftOffer.Role.COOK, ShiftOffer.Role.COOK_DELIVERY,
                 ShiftOffer.Role.CONTRIBUTOR]
SIGNED_UP = [ShiftOffer.Status.ACCEPTED, ShiftOffer.Status.COMPLETED]


class MealRankingView(APIView):
    """GET: the ranking. POST {meals}: set my family's number."""
    permission_classes = [IsAuthenticated]

    def offers(self, shift):
        return ShiftOffer.objects.filter(
            shift__in=grouped_shifts(shift), status__in=SIGNED_UP,
            role__in=COOKING_ROLES).select_related("family")

    def payload(self, request, shift):
        family = get_user_family(request.user)
        needed = sum(s.meals_needed for s in grouped_shifts(shift))
        meals = {}
        for offer in self.offers(shift):
            fam = offer.family
            if fam.is_demo and (family is None or fam.pk != family.pk):
                continue
            meals[fam] = max(meals.get(fam) or 0, offer.meals_pledged or 0)
        ranked = sorted(meals.items(), key=lambda item: (
            -item[1], display_name(item[0].name)))
        rows, rank, last = [], 0, None
        for position, (fam, count) in enumerate(ranked, 1):
            if count != last:
                rank, last = position, count
            rows.append({
                "rank": rank if count else None,
                "family_name": display_name(fam.name),
                "meals": count or None,
                "is_mine": family is not None and fam.pk == family.pk})
        return {"meals_needed": needed,
                "meals_total": sum(meals.values()), "families": rows}

    def get(self, request, shift_id):
        shift = primary_of(shift_or_404(request, shift_id))
        return Response(self.payload(request, shift))

    def post(self, request, shift_id):
        shift = primary_of(shift_or_404(request, shift_id))
        family = get_user_family(request.user)
        me = FamilyMember.objects.filter(
            user=request.user, family=family).first()
        if me is not None and me.is_minor:
            raise PermissionDenied("Ask an adult in your family to do this.")
        mine = self.offers(shift).filter(family=family) if family else None
        if not mine:
            raise PermissionDenied("Sign up to cook first.")
        needed = sum(s.meals_needed for s in grouped_shifts(shift))
        try:
            meals = int(str(request.data.get("meals")).strip())
        except ValueError:
            meals = 0
        if not 1 <= meals <= needed:
            raise ValidationError(
                {"detail": f"Enter a whole number from 1 to {needed}."})
        mine.update(meals_pledged=meals)
        return Response(self.payload(request, shift))
