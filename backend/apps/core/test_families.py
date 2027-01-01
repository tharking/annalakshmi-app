"""Show/hide test families (#245), server-enforced.

One resolution rule everywhere: an explicit per-user toggle wins;
unset (null) auto-resolves ON only for a test-account login (own
phone is fictional 555-01XX, or own family is flagged test) and OFF
for everyone with a real number, organizers included. Real-number
users turn it on explicitly in Profile > Debug options to debug;
test accounts see test data by default so testing still works.
"""
from apps.core.utils import is_fictional_phone


def _user_of(request_or_user):
    if request_or_user is None:
        return None
    user = getattr(request_or_user, "user", request_or_user)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return user


def show_test_data(request_or_user):
    """True when this viewer sees test families and their data."""
    request = request_or_user if hasattr(request_or_user, "user") else None
    if request is not None:
        cached = getattr(request, "_show_test_data", None)
        if cached is not None:
            return cached
    user = _user_of(request_or_user)
    if user is None:
        result = False
    elif getattr(user, "show_test_families", None) is not None:
        result = bool(user.show_test_families)
    elif is_fictional_phone(getattr(user, "phone", "")):
        result = True
    else:
        from apps.core.permissions import get_user_family

        family = get_user_family(user)
        result = bool(family is not None and family.is_demo)
    if request is not None:
        request._show_test_data = result
    return result


def exclude_test_families(qs, request_or_user, family_field="family"):
    """Exclude test-family rows unless the viewer shows test data.

    family_field is the FK path to Family ("family" default, None
    when qs itself is Family). Own-family rows are the caller's
    responsibility to keep where spec says so (own history)."""
    if show_test_data(request_or_user):
        return qs
    if family_field:
        return qs.exclude(**{f"{family_field}__is_demo": True})
    return qs.exclude(is_demo=True)
