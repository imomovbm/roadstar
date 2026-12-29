"""Moving all data to another database: site_data."""
import gzip
import json
import os
import tempfile
from datetime import UTC, datetime
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase, override_settings

from contracts.models import ActivityLog, ContractNew
from contracts.tests import Fixtures
from users.models import Department


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class SiteDataTests(Fixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, 'roadstar.jsonl.gz')
        self.contract = self.create()
        self.moment = datetime(2026, 1, 1, 12, 0, 0, 123, tzinfo=UTC)
        Department.objects.update(department_name="«ЙЎҚҒҲ» O'zbekiston 😀", created_at=self.moment)

    def run_command(self, action, file=None):
        out = StringIO()
        call_command('site_data', action, file or self.file, stdout=out)
        return out.getvalue()

    def refused(self, action, words, file=None):
        with self.assertRaisesMessage(CommandError, words):
            self.run_command(action, file)

    def change_file(self, change):
        with gzip.open(self.file, 'rt') as lines:
            rows = [json.loads(line) for line in lines]
        change(rows)
        with gzip.open(self.file, 'wt') as lines:
            lines.writelines(json.dumps(row) + '\n' for row in rows)

    def test_everything_arrives(self):
        number, logs = self.contract.pk, ActivityLog.objects.count()
        self.assertIn('1  contracts.contractnew', self.run_command('save'))
        call_command('flush', interactive=False, verbosity=0)
        self.assertIn('every value is the same', self.run_command('load'))
        contract = ContractNew.objects.get()
        self.assertEqual((contract.pk, contract.paragraph_numbers, contract.summ), (number, [2, 3, 4, 5], 4_500_000))
        self.assertEqual((contract.partner.department_name, ActivityLog.objects.count()), ("«ЙЎҚҒҲ» O'zbekiston 😀", logs))
        self.assertEqual(contract.partner.created_at, self.moment)
        self.client.force_login(contract.author)
        self.assertGreater(self.create().pk, number)  # not a number that is in use

    def test_never_over_existing_data(self):
        self.run_command('save')
        self.refused('save', 'exists already')
        self.refused('load', 'already has users or contracts')
        self.refused('load', 'no such file', self.file + '.jsonl.gz')
        self.refused('save', 'must end in', 'roadstar.json')

    def test_a_damaged_file_leaves_nothing(self):
        self.run_command('save')
        self.change_file(lambda rows: [row['fields'].update(item=999) for row in rows if row['model'] == 'contracts.contractitem'])
        call_command('flush', interactive=False, verbosity=0)
        self.refused('load', 'Nothing was loaded')
        self.assertFalse(User.objects.exists() or ContractNew.objects.exists())

    def test_a_value_that_the_new_database_changes(self):
        self.run_command('save')
        self.change_file(lambda rows: [row['fields'].update(summ='7') for row in rows if row['model'] == 'contracts.contractnew'])
        call_command('flush', interactive=False, verbosity=0)
        self.refused('load', f'contracts.contractnew number {self.contract.pk} is not the same')
        self.assertFalse(ContractNew.objects.exists())
