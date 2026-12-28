from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from .models import UserProfile


def department_required(view):
    """
    Log in and have a department selected. The profile, with its user and
    department already loaded, is available as ``request.profile``.
    """
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        profile = (
            UserProfile.objects.select_related('user', 'department')
            .filter(user=request.user).first()
        )
        if profile is None or profile.department is None:
            return redirect('users:choose_department')
        request.profile = profile
        return view(request, *args, **kwargs)
    return wrapper
