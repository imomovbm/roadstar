"""Search, paging and Excel export used by the list pages."""
import re
from datetime import date, datetime, time, timedelta

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _

from .xlsx import write_xlsx

PAGE_SIZE = 25


def paginate(request, queryset, per_page=PAGE_SIZE, count=None):
    """
    The requested page; a wrong or too large number gives the nearest real one.
    `count`: how many rows there are, if the page has counted them already.
    """
    paginator = Paginator(queryset, per_page)
    if count is not None:
        paginator.count = count
    page = paginator.get_page(request.GET.get('page'))
    page.numbers = list(page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1))
    return page


def _date(text):
    try:
        return parse_date((text or '').strip())
    except ValueError:  # well formed but impossible, such as 2026-02-31
        return None


def requested_period(request):
    """
    (start, end, error) from ?from=&to=, or from the older ?date_range=A to B links.
    A reversed range is put in order.
    """
    texts = [request.GET.get('from', ''), request.GET.get('to', '')]
    legacy = request.GET.get('date_range', '').strip()
    if legacy and not any(texts):
        parts = re.split(r'\s+to\s+', legacy)
        texts = [parts[0], parts[-1]]
    dates = [_date(text) for text in texts]
    error = any(text.strip() and not date for text, date in zip(texts, dates))
    start, end = dates
    if start and end and start > end:
        start, end = end, start
    return start, end, error


def _midnight(day):
    # A database cannot compare every year that a person can type.
    return timezone.make_aware(datetime.combine(min(max(day, date(1000, 1, 2)), date(9999, 12, 30)), time.min))


def within_days(field, start, end):
    """
    The filter for a date and time between two days of our time zone; None leaves a side open. Django's `__date`
    does the same, but in MariaDB it needs a list of time zones, which a hosting may not have loaded.
    """
    days = Q()
    if start:
        days &= Q(**{f'{field}__gte': _midnight(start)})
    if end:
        days &= Q(**{f'{field}__lt': _midnight(min(end, date(9999, 12, 29)) + timedelta(days=1))})
    return days


def period_presets():
    today = timezone.localdate()
    month = today.replace(day=1)
    previous_end = month - timedelta(days=1)
    return [
        (_('Bugun'), today, today),
        (_('Shu oy'), month, today),
        (_("O'tgan oy"), previous_end.replace(day=1), previous_end),
        (_('Shu yil'), today.replace(month=1, day=1), today),
    ]


def xlsx_response(filename, headers, rows, widths=()):
    response = HttpResponse(
        write_xlsx(_('Ro\'yxat'), headers, rows, widths),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = content_disposition_header(True, filename)
    return response
