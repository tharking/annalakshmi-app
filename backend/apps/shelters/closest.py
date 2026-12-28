"""Family shelter picks + closest-by-ZIP (Phase 5).

Picks are active eligible ShelterVolunteer rows (the nearby set:
a picked shelter plus its direct 10-mile neighbors). No picks +
home ZIP => closest shelter by coarse ZIP centroid to shelter
coordinates, plus that shelter's direct 10-mile neighbors.
No picks + no ZIP => no restriction (never starve invites).
Home address is never geocoded; ZIP is never exposed to others.
"""
import math

ZIP_CENTROIDS = {
    "98004": (47.610, -122.201), "98005": (47.581, -122.158),
    "98006": (47.569, -122.131), "98007": (47.621, -122.143),
    "98008": (47.615, -122.121), "98011": (47.821, -122.190),
    "98012": (47.839, -122.178), "98014": (47.741, -122.078),
    "98021": (47.821, -122.219), "98026": (47.796, -122.178),
    "98027": (47.537, -122.037), "98028": (47.760, -122.208),
    "98029": (47.578, -122.011), "98033": (47.678, -122.183),
    "98034": (47.719, -122.165), "98036": (47.821, -122.320),
    "98037": (47.840, -122.280), "98039": (47.633, -122.237),
    "98040": (47.570, -122.222), "98052": (47.674, -122.121),
    "98056": (47.534, -122.186), "98057": (47.480, -122.217),
    "98058": (47.447, -122.158), "98059": (47.403, -122.043),
    "98065": (47.527, -121.843), "98074": (47.613, -122.032),
    "98075": (47.594, -122.017), "98001": (47.324, -122.227),
    "98002": (47.308, -122.182), "98003": (47.322, -122.310),
    "98010": (47.371, -122.045), "98022": (47.277, -122.035),
    "98023": (47.323, -122.357), "98030": (47.383, -122.234),
    "98031": (47.383, -122.110), "98032": (47.383, -122.234),
    "98042": (47.360, -122.057), "98055": (47.447, -122.082),
    "98092": (47.324, -122.227), "98101": (47.610, -122.334),
    "98103": (47.677, -122.344), "98105": (47.661, -122.290),
    "98115": (47.686, -122.291), "98117": (47.688, -122.382),
    "98125": (47.728, -122.303), "98133": (47.739, -122.345),
    "98155": (47.755, -122.303), "98177": (47.739, -122.370),
    "98188": (47.441, -122.296), "98275": (47.913, -122.284),
    "98371": (47.187, -122.293), "98402": (47.252, -122.444),
}
PREFIX_CENTROIDS = {
    "980": (47.620, -122.180), "981": (47.640, -122.330),
    "982": (47.980, -122.200), "983": (47.200, -122.300),
    "984": (47.250, -122.440),
}

def zip_coords(home_zip):
    z = "".join(c for c in str(home_zip or "") if c.isdigit())[:5]
    if len(z) != 5:
        return None
    return ZIP_CENTROIDS.get(z) or PREFIX_CENTROIDS.get(z[:3])

def _miles(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (math.sin((lat2-lat1)/2)**2
         + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))

def picked_shelter_ids(program, family):
    from .models import ShelterVolunteer
    return set(ShelterVolunteer.objects.filter(
        family=family, is_active=True, eligible=True,
        shelter__program=program).values_list("shelter_id", flat=True))

def closest_shelter(program, family):
    coords = zip_coords(getattr(family, "home_zip", ""))
    if coords is None:
        return None
    best, best_miles = None, None
    for shelter in program.shelters.filter(is_active=True):
        if shelter.latitude is None or shelter.longitude is None:
            continue
        miles = _miles(coords, (shelter.latitude, shelter.longitude))
        if best_miles is None or miles < best_miles:
            best, best_miles = shelter, miles
    return best

def serve_shelter_ids(program, family):
    """Shelter ids this family matches for invites, or None =
    unrestricted (no picks, no usable ZIP). Picks win; else the
    closest shelter by ZIP plus its direct 10-mile neighbors,
    minus any shelter the family explicitly left or was made
    ineligible for (a sticky leave is never undone by the ZIP
    fallback)."""
    picks = picked_shelter_ids(program, family)
    if picks:
        return picks
    closest = closest_shelter(program, family)
    if closest is None:
        return None
    from .models import ShelterVolunteer
    from .nearby import nearby_shelters

    ids = {s.id for s in nearby_shelters(closest)}
    sticky = set(ShelterVolunteer.objects.filter(
        family=family, shelter_id__in=ids).exclude(
        is_active=True, eligible=True).values_list(
        "shelter_id", flat=True))
    return ids - sticky
