from django.utils.functional import SimpleLazyObject

from contracts.notifications import bell
from .models import UserProfile


def workspace(request):
    """
    The signed-in user's profile, and the bell with the messages that could not
    be delivered to the clients of the chosen organisation. Lazy: a page that does not show them pays nothing.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}

    def load_profile():
        loaded = getattr(request, 'profile', None)
        return loaded or UserProfile.objects.select_related('user', 'department').filter(user=user).first()

    profile = SimpleLazyObject(load_profile)

    def load_bell():
        return bell(profile.department_id if profile else None)

    return {'profile': profile, 'bell': SimpleLazyObject(load_bell)}
