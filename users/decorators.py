from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .models import Department, UserProfile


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


def is_superadmin(user):
    """The administrator of the whole site: a superuser, or a profile with the SuperAdmin role."""
    return user.is_superuser or UserProfile.objects.filter(user_id=user.pk, role='superadmin').exists()


def superadmin_required(view):
    """Log in as a SuperAdmin. Everybody else gets the "no permission" page."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_superadmin(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def departments_of(user):
    """The organisations that this person may open."""
    profile = UserProfile.objects.select_related('user').filter(user_id=user.pk).first()
    return profile.allowed_departments() if profile else Department.objects.all()


def may_open(user, department_id):
    """False when the admin panel limits this person to other organisations."""
    profile = UserProfile.objects.select_related('user').filter(user_id=user.pk).first()
    limit = profile.department_ids() if profile else None
    return limit is None or department_id in limit
