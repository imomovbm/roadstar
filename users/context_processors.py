from django.utils.functional import SimpleLazyObject

from contracts.notifications import bell
from .decorators import profile_of


def workspace(request):
    """
    The signed-in user's profile, and the bell with the messages that could not
    be delivered to the clients of the chosen organisation. Lazy: a page that does not show them pays nothing.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}

    profile = SimpleLazyObject(lambda: profile_of(user))

    def load_bell():
        return bell(profile.department_id if profile else None)

    return {'profile': profile, 'bell': SimpleLazyObject(load_bell)}
