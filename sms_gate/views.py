import logging
import re
from io import BytesIO

import openpyxl
import xlrd  # reads legacy .xls files
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

CONTRACT_ROW = re.compile(r"^№.*\d.* от \d{2}\.\d{2}\.\d{4}$")
MINIMUM = 1_000_000  # smaller debts and advances are not shown
DEBT, ADVANCE = 9, 10  # columns J and K


def parse_number(value):
    """1 234 567,89 / 1,234,567.89 / 1234567.89 -> float; anything else is 0."""
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r'\s', '', str(value or ''))
    if re.fullmatch(r'-?\d+,\d{1,2}', text):
        text = text.replace(',', '.')
    try:
        return float(text.replace(',', ''))
    except ValueError:
        return 0


def read_rows(file):
    """Rows of the first sheet of an .xls or .xlsx file."""
    data = file.read()
    if data[:2] == b'PK':  # .xlsx is a zip archive
        book = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
        yield from book.worksheets[0].iter_rows(values_only=True)
    else:
        sheet = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
        for number in range(sheet.nrows):
            yield sheet.row_values(number)


def find_balances(rows):
    clients = []
    for row in rows:
        name = str(row[0] or '').strip() if row else ''
        if not CONTRACT_ROW.match(name):
            continue
        cells = list(row) + [None] * (ADVANCE + 1 - len(row))
        debt, advance = parse_number(cells[DEBT]), parse_number(cells[ADVANCE])
        if debt >= MINIMUM or advance >= MINIMUM:
            clients.append({'contract': name.replace('от', _('raqamli')), 'debt': debt, 'advance': advance})
    return clients


def doi(request):
    return HttpResponse("Shaxi style bolmasin eee")


@login_required
def index(request):
    return render(request, "sms_gate/sms.html")


@login_required
def send_sms(request):
    context = {}
    if request.method == 'POST':
        file = request.FILES.get('excel_file')
        if file is None:
            messages.error(request, _("Avval Excel faylni tanlang."))
        else:
            try:
                clients = find_balances(read_rows(file))
            except Exception:  # a damaged or different file must not break the page
                logger.warning("Debt file %s was not read", file.name, exc_info=True)
                messages.error(request, _("Faylni o'qib bo'lmadi. U .xls yoki .xlsx ekanini va buzilmaganini tekshiring."))
            else:
                context = {
                    'checked': True,
                    'file_name': file.name,
                    'clients': clients,
                    'total_debt': sum(c['debt'] for c in clients),
                    'total_advance': sum(c['advance'] for c in clients),
                }
                messages.success(request, _("%(total)s ta mijoz topildi.") % {'total': len(clients)})
    return render(request, "sms_gate/sms.html", context)
