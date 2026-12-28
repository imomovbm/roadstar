import re

import xlrd  # reads legacy .xls files
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render

def parse_number(value):
    try:
        return float(value.replace(',', ''))
    except:
        return 0

def doi(request):
    return(HttpResponse("Shaxi style bolmasin eee"))

@login_required
def index(request):
    return render(request, "sms_gate/sms.html")

@login_required
def send_sms(request):
    clients = []  # always defined, regardless of method or exceptions

    if request.method == 'POST':
        try:
            excel_file = request.FILES['excel_file']
            wb = xlrd.open_workbook(file_contents=excel_file.read())
            ws = wb.sheet_by_index(0)

            pattern = r"^№.*\d.* от \d{2}\.\d{2}\.\d{4}$"

            for row_num in range(ws.nrows):
                contract_id = str(ws.cell_value(row_num, 0)).strip()  # column A

                if not re.match(pattern, contract_id):
                    continue

                debt = ws.cell_value(row_num, 9)    # column J
                advance = ws.cell_value(row_num, 10)  # column K

                if debt in (None, '') and advance in (None, ''):
                    continue

                debt_val = parse_number(str(debt)) if debt else 0
                advance_val = parse_number(str(advance)) if advance else 0

                if debt_val < 1000000 and advance_val < 1000000:
                    continue

                contract_id = contract_id.replace('от', 'raqamli')
                clients.append((contract_id, debt_val, advance_val))

            messages.success(request, f"{len(clients)} ta mijoz topildi. SMS hali yuborilmadi.")

        except Exception as e:
            messages.error(request, f"Xatolik: {str(e)}")

    return render(request, "sms_gate/sms.html", {"clients": clients})
