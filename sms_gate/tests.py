from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from sms_gate.views import parse_number


class DebtFileTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('operator'))

    def upload(self, data, name='qarz.xlsx'):
        return self.client.post(reverse('sms_gate:send_sms'), {'excel_file': SimpleUploadedFile(name, data)})

    def test_xlsx_file(self):
        book = Workbook()
        blank = [None] * 8
        book.active.append(['№ 25 от 01.12.2026', *blank, 2500000, None])
        book.active.append(['№ 26 от 02.12.2026', *blank, None, '1 500 000,50'])
        book.active.append(['№ 27 от 03.12.2026', *blank, 999999, None])
        book.active.append(['Jami', *blank, 9999999, None])
        data = BytesIO()
        book.save(data)
        context = self.upload(data.getvalue()).context
        self.assertEqual([(c['debt'], c['advance']) for c in context['clients']], [(2500000, 0), (0, 1500000.5)])
        self.assertEqual((context['total_debt'], context['total_advance']), (2500000, 1500000.5))

    def test_other_file_shows_a_message(self):
        self.assertContains(self.upload(b'bu excel emas'), 'alert-danger')
        self.assertEqual(self.client.post(reverse('sms_gate:send_sms')).status_code, 200)

    def test_parse_number(self):
        self.assertEqual([parse_number(value) for value in ('1 234 567,89', '1,234,567.89', 12, None, 'x')],
                         [1234567.89, 1234567.89, 12, 0, 0])
