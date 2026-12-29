"""What keeps the site fast: files that browsers keep, small pages, quick Excel files, a prepared process."""
import gc
import tempfile
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from contracts.models import ContractNew
from contracts.tests import Fixtures
from roadstar_project.warmup import warm_up
from users.templatetags.ui import _content_hash
from users.xlsx import write_xlsx

FILE = 'roadstar/js/app.js'


class StaticFilesTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_collected_folder_has_the_rules_for_apache(self):
        with override_settings(STATIC_ROOT=self.root):
            call_command('collectstatic', interactive=False, verbosity=0)
        rules = (self.root / 'roadstar/.htaccess').read_text()
        self.assertIn('max-age=31536000, immutable', rules)

    def test_address_follows_the_file_that_apache_sends(self):
        with override_settings(STATIC_ROOT=self.root):
            own = _content_hash(FILE)
            (self.root / 'roadstar/js').mkdir(parents=True)
            (self.root / FILE).write_text('old')  # the code was updated, but nobody ran collectstatic
            old = _content_hash(FILE)
            self.assertNotEqual(own, old)
            with override_settings(DEBUG=True):
                self.assertEqual(_content_hash(FILE), own)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class PageTests(Fixtures, TestCase):
    def test_pages_are_compressed_and_files_are_not(self):
        contract = self.create()
        client = Client(headers={'accept-encoding': 'gzip'})
        client.force_login(self.user)
        page = client.get(reverse('contracts:index'))
        self.assertEqual(page.headers['Content-Encoding'], 'gzip')
        self.assertLess(len(page.content), len(self.client.get(reverse('contracts:index')).content) / 3)
        for url in (reverse('contracts:pdf', args=[contract.public_token]), reverse('contracts:index') + '?export=xlsx'):
            self.assertNotIn('Content-Encoding', client.get(url).headers, url)

    def test_numbers_above_and_below_the_list_agree(self):
        for _i in range(3):
            contract = self.create()
        ContractNew.objects.filter(pk=contract.pk).update(canceled=True)
        for status, count in (('', 3), ('open', 2), ('canceled', 1), ('closed', 0)):
            page = self.client.get(reverse('contracts:index'), {'contract_status': status}).context
            self.assertEqual((page['page'].paginator.count, len(page['page']), page['summ'] or 0), (count, count, count * 4_500_000))

    def test_the_profile_is_read_once(self):
        contract = self.create()
        with CaptureQueriesContext(connection) as seen:
            self.detail(contract)
        profile = f"FROM {connection.ops.quote_name('users_userprofile')} "
        self.assertEqual(sum(profile in query['sql'] for query in seen), 1)


class ExcelTests(SimpleTestCase):
    def test_what_is_written_is_read_back(self):
        rows = [['=1+1', 'a\x00\x0b&<b>\ud800 \n2 ', date(2024, 2, 29)], [None, '', -5], [10 ** 12, 'x' * 40_000, 'oxiri']]
        sheet = load_workbook(BytesIO(write_xlsx("Ro'yxat & <1>", ['Bir', 'Ikki<', 'Uch'], rows, [5, 6.5, 7]))).active
        self.assertEqual((sheet.title, sheet.freeze_panes, sheet.column_dimensions['B'].width), ("Ro'yxat & <1>", 'A2', 6.5))
        self.assertEqual([(cell.value, cell.font.b) for cell in sheet[1]], [('Bir', True), ('Ikki<', True), ('Uch', True)])
        self.assertEqual((sheet['A2'].value, sheet['A2'].data_type), ('=1+1', 's'))
        self.assertEqual((sheet['B2'].value, sheet['C2'].value.date()), ('a&<b> \n2 ', date(2024, 2, 29)))
        self.assertEqual([cell.value for cell in sheet[3]], [None, None, -5])
        self.assertEqual((sheet['A4'].value, sheet['A4'].number_format, len(sheet['B4'].value)), (10 ** 12, '#,##0', 32_767))

    def test_long_list(self):
        sheet = load_workbook(BytesIO(write_xlsx('A', ['A'], ([number] for number in range(1234))))).active
        self.assertEqual([row[0] for row in sheet.values][1:], list(range(1234)))


class ProcessTests(TestCase):
    def setUp(self):
        limits = gc.get_threshold()
        self.addCleanup(gc.set_threshold, *limits)
        self.addCleanup(gc.unfreeze)

    def test_a_new_process_is_prepared(self):
        with self.assertNoLogs('roadstar_project.warmup'), self.assertNumQueries(0):
            warm_up()
        self.assertGreater(gc.get_freeze_count(), 1000)

    def test_the_site_starts_even_if_that_fails(self):
        with patch('roadstar_project.warmup.get_template', side_effect=OSError), self.assertLogs('roadstar_project.warmup', 'ERROR'):
            warm_up()

    def test_old_passwords_work_and_become_the_new_kind(self):
        user = User.objects.create(username='operator', password=make_password('eski-parol', hasher='pbkdf2_sha256'))
        self.assertTrue(self.client.login(username='operator', password='eski-parol'))
        user.refresh_from_db()
        self.assertTrue(user.password.startswith('scrypt$') and check_password('eski-parol', user.password))
        self.assertTrue(self.client.login(username='operator', password='eski-parol'))
