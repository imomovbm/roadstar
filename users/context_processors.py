from datetime import timedelta

from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from contracts.models import Notification
from .models import UserProfile


def workspace(request):
    """
    The signed-in user's profile and the messages that could not be delivered,
    for the sidebar and the bell. Lazy: a page that does not show them pays nothing.
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {}

    def load_profile():
        loaded = getattr(request, 'profile', None)
        return loaded or UserProfile.objects.select_related('user', 'department').filter(user=user).first()

    profile = SimpleLazyObject(load_profile)

    def load_failed():
        if not profile or not profile.department_id:
            return []
        return list(
            Notification.objects
            .filter(
                status=Notification.FAILED,
                contract__deleted=False,
                contract__partner_id=profile.department_id,
                created_at__gte=timezone.now() - timedelta(days=30),
            )
            .select_related('contract__client_company', 'contract__client_person')
            .order_by('-pk')[:20]
        )

    return {'profile': profile, 'failed_messages': SimpleLazyObject(load_failed)}
