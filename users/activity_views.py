"""The log page: who created, changed or deleted what, and when. Written by contracts/activity.py."""
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.shortcuts import render
from django.utils.translation import gettext as _

from contracts.activity import KINDS, describe
from contracts.models import ActivityLog
from .decorators import superadmin_required
from .listing import paginate, period_presets, requested_period
from .models import Department


@superadmin_required
def index(request):
    logs = ActivityLog.objects.all()

    start, end, period_error = requested_period(request)
    if period_error:
        messages.warning(request, _("Sana noto'g'ri. Kun, oy va yilni tekshiring."))
    if start:
        logs = logs.filter(created_at__date__gte=start)
    if end:
        logs = logs.filter(created_at__date__lte=end)
    query = request.GET.get('q', '').strip()
    for word in query.split():
        logs = logs.filter(Q(label__icontains=word) | Q(author_name__icontains=word) | Q(author__username__icontains=word))

    chosen = {name: request.GET.get(name, '') for name in ('user', 'department', 'object', 'kind', 'event')}
    for name, field in (('user', 'author'), ('department', 'department'), ('object', 'object_id')):
        if chosen[name].isdecimal():
            logs = logs.filter(**{field: chosen[name]})
        else:
            chosen[name] = ''
    if chosen['kind'] in KINDS:
        logs = logs.filter(content_type=ContentType.objects.get_for_model(KINDS[chosen['kind']][0]))
    if chosen['event'] in dict(ActivityLog.EVENT_CHOICES):
        logs = logs.filter(event=chosen['event'])

    page = paginate(request, logs.select_related('author', 'content_type', 'department').order_by('-pk'), per_page=50)
    page.object_list = describe(page.object_list)
    return render(request, 'users/activity.html', {
        'page': page,
        'query': query,
        'chosen': chosen,
        'start': start,
        'end': end,
        'presets': period_presets(),
        'is_filtered': bool(query or start or end or any(chosen.values())),
        'filters': [
            ('user', _("Kim"), _("Barcha xodimlar"),
             [(str(user.pk), user.get_full_name() or user.username) for user in User.objects.order_by('username')]),
            ('event', _("Harakat"), _("Barcha harakatlar"), ActivityLog.EVENT_CHOICES),
            ('kind', _("Nima"), _("Barcha ma'lumotlar"), [(key, name) for key, (_model, name) in KINDS.items()]),
            ('department', _("Tashkilot"), _("Barcha tashkilotlar"),
             [(str(pk), name) for pk, name in Department.objects.order_by('department_name').values_list('pk', 'department_name')]),
        ],
    })
