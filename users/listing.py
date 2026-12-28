"""Search, paging and Excel export used by the list pages."""
import re
from datetime import timedelta

from django.core.paginator import Paginator
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

PAGE_SIZE = 25


def paginate(request, queryset, per_page=PAGE_SIZE):
    """The requested page; a wrong or too large number gives the nearest real one."""
    page = Paginator(queryset, per_page).get_page(request.GET.get('page'))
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
    """Excel file built row by row, so a long list does not fill the memory."""
    book = Workbook(write_only=True)
    sheet = book.create_sheet(_('Ro\'yxat'))
    sheet.freeze_panes = 'A2'
    for index, width in enumerate(widths):
        sheet.column_dimensions[chr(ord('A') + index)].width = width

    def cell(value, bold=False):
        result = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            result.data_type = 's'  # a client name that starts with "=" is text, not a formula
        if bold:
            result.font = Font(bold=True)
        elif isinstance(value, int):
            result.number_format = '#,##0'
        return result

    sheet.append([cell(header, bold=True) for header in headers])
    for row in rows:
        sheet.append([cell(value) for value in row])

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = content_disposition_header(True, filename)
    book.save(response)
    return response
