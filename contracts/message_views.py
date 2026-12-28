"""The history of e-mails and SMS of the chosen organisation, and the "mark as read" ticks."""
from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy, pgettext_lazy
from django.views.decorators.http import require_POST

from users.decorators import department_required
from users.listing import paginate, period_presets, requested_period
from .models import Notification
from .notifications import bell

SEARCH = ['contract__code', 'recipient', 'contract__client_company__client_name', 'contract__client_person__client_name']

# The tabs above the list: name in the address -> (filter, title, icon)
TABS = {
    'unread': (Notification.UNREAD, pgettext_lazy("ko'plik", "O'qilmagan"), 'bell'),
    'sent': (Q(status=Notification.SENT), pgettext_lazy("ko'plik", 'Yuborilgan'), 'check-circle'),
    'failed': (Q(status=Notification.FAILED), pgettext_lazy("ko'plik", 'Yetib bormagan'), 'x-circle'),
    'waiting': (Q(status__in=[Notification.PENDING, Notification.SENDING]), gettext_lazy('Navbatda'), 'clock'),
}


@department_required
def index(request):
    rows = Notification.objects.filter(contract__partner=request.profile.department)

    start, end, period_error = requested_period(request)
    if period_error:
        messages.warning(request, _("Sana noto'g'ri. Kun, oy va yilni tekshiring."))
    if start:
        rows = rows.filter(created_at__date__gte=start)
    if end:
        rows = rows.filter(created_at__date__lte=end)
    query = request.GET.get('q', '').strip()
    for word in query.split():
        rows = rows.filter(Q(*[(f'{field}__icontains', word) for field in SEARCH], _connector=Q.OR))

    counts = rows.aggregate(all=Count('id'), **{key: Count('id', filter=tab[0]) for key, tab in TABS.items()})
    status = request.GET.get('status')
    if status in TABS:
        rows = rows.filter(TABS[status][0])
    else:
        status = 'all'
    rows = rows.select_related('contract__client_company', 'contract__client_person', 'read_by').defer('contract__sections').order_by('-pk')

    return render(request, 'contracts/messages.html', {
        'page': paginate(request, rows),
        'query': query,
        'status': status,
        'tabs': [('all', _('Barchasi'), counts['all'], 'envelope')] + [
            (key, title, counts[key], icon) for key, (_filter, title, icon) in TABS.items()],
        'start': start,
        'end': end,
        'presets': period_presets(),
        'is_filtered': bool(query or start or end or status != 'all'),
    })


@require_POST
@department_required
def mark_read(request, pk=None):
    """
    Two ticks: nobody has to look at this failed message any more. The mark is for the whole
    organisation, because one of the staff is enough to deal with it. Without `pk`: every
    message that had failed before the page was opened. `undo` takes the mark away.
    """
    rows = Notification.objects.filter(contract__partner=request.profile.department, status=Notification.FAILED)
    if pk is not None:
        rows = rows.filter(pk=pk)
        if not rows.exists():
            raise Http404
    else:
        try:
            shown_at = parse_datetime(request.POST.get('shown_at', ''))
        except ValueError:
            shown_at = None
        if shown_at and timezone.is_aware(shown_at):
            rows = rows.filter(Q(locked_at=None) | Q(locked_at__lte=shown_at))

    if 'undo' in request.POST:
        rows.update(read_at=None, read_by=None)
    else:
        rows.filter(read_at=None).update(read_at=timezone.now(), read_by=request.user)

    if request.headers.get('X-Requested-With') == 'fetch':  # app.js puts it in place of the old list
        return render(request, 'contracts/_bell.html', {'bell': bell(request.profile.department_id)})
    return redirect(page_before(request, 'contracts:messages'))


def page_before(request, otherwise):
    """The page of this site that the button was on."""
    address = request.META.get('HTTP_REFERER', '')
    return address if url_has_allowed_host_and_scheme(address, {request.get_host()}) else otherwise
