"""The product table: its columns are chosen in the template of an organisation or in one contract."""
import json
from io import BytesIO

from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document

from contracts.columns import NAMES
from contracts.goods import COLUMNS, standard_columns
from contracts.models import ActivityLog, ContractTemplate
from contracts.tests import Fixtures, editor_text
from users.models import UserProfile

NAME = {'data': 'name', 'title': 'Маҳсулот'}
AMOUNT = {'data': 'amount', 'title': 'Сони'}
TOTAL = {'data': 'total', 'title': 'Жами'}


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class ColumnTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.template = reverse('contracts:template', args=[self.department.pk])

    def save(self, columns, url=None, name=None):
        """Sends the points editor with these columns, and the text as it is."""
        url = url or self.template
        page = self.client.get(url)
        return self.client.post(name or url, {
            'version': page.context['version'], 'sections': json.dumps(editor_text(page)),
            'columns': columns if isinstance(columns, str) else json.dumps(columns)})

    def stored(self):
        return ContractTemplate.objects.get(department=self.department).columns

    def editor(self, contract):
        return reverse('contracts:context', args=[contract.pk])

    def titles(self, contract):
        return [column.title for column in self.detail(contract).context['table'].columns]

    def word_rows(self, contract):
        word = self.client.get(reverse('contracts:docx', args=[contract.public_token]))
        return [[cell.text for cell in row.cells] for row in Document(BytesIO(word.content)).tables[0].rows]

    def test_new_contracts_get_the_table_of_the_template(self):
        before = self.create()
        self.assertRedirects(self.save([NAME, AMOUNT, TOTAL]),
                             reverse('users:edit_department', args=[self.department.pk]))
        contract = self.create(**{'note[]': ['Оқ, 2024', '']})
        self.assertEqual(self.titles(contract), ['Маҳсулот', 'Сони', 'Жами'])
        self.assertEqual([row[:2] for row in self.word_rows(contract)], [
            ['Маҳсулот', 'Сони'], ['Damas <2024> & Labo Оқ, 2024', '2'], ['Damas <2024> & Labo', '1'], ['ЖАМИ:', '']])
        self.assertEqual(self.client.get(reverse('contracts:pdf', args=[contract.public_token])).status_code, 200)

        self.assertIsNone(before.columns)
        self.assertEqual(self.titles(before), [column['title'] for column in standard_columns()])

    def test_the_table_of_one_contract(self):
        contract, other = self.create(), self.create()
        self.assertRedirects(self.save([NAME, TOTAL], self.editor(contract)), reverse('contracts:detail', args=[contract.pk]))
        self.assertEqual(self.titles(contract), ['Маҳсулот', 'Жами'])
        self.assertEqual(len(self.titles(other)), 11)
        self.assertFalse(ContractTemplate.objects.exists())
        text_before = contract.sections
        contract.refresh_from_db()
        self.assertEqual(contract.sections, text_before)
        self.save(standard_columns(), self.editor(contract))
        contract.refresh_from_db()
        self.assertIsNone(contract.columns)

    def test_an_edited_contract_keeps_its_table(self):
        self.save([NAME, TOTAL])
        contract = self.create()
        self.save([NAME, AMOUNT])
        later = self.create()
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]), self.form(client_id=contract.client_company_id))
        self.assertEqual((self.titles(contract), self.titles(later)), (['Маҳсулот', 'Жами'], ['Маҳсулот', 'Сони']))

    def test_wrong_columns_are_refused(self):
        for wrong in ('', '{}', '[1]', '[]', [TOTAL], [NAME, NAME], [NAME, {'data': 'price', 'title': 'x'}], [NAME, {'data': 'total'}],
                      [NAME, {**TOTAL, 'title': ' '}], [NAME, {**TOTAL, 'title': 'x' * 101}]):
            self.assertContains(self.save(wrong), 'alert-danger')
            self.assertEqual(self.save(wrong, name=reverse('contracts:preview_template', args=[self.department.pk])).status_code, 400)
        self.assertFalse(ContractTemplate.objects.exists())

    def test_what_was_typed_stays_when_somebody_else_saved(self):
        sections = editor_text(self.client.get(self.template))
        answer = self.client.post(self.template, {
            'version': 'old', 'sections': json.dumps(sections), 'columns': json.dumps([NAME, TOTAL])})
        self.assertContains(answer, 'boshqa xodim')
        self.assertEqual(answer.context['columns']['columns'], [NAME, TOTAL])
        self.assertTrue(answer.context['unsaved'])

    def test_a_page_from_before_the_columns_does_not_reset_them(self):
        self.save([NAME, TOTAL])
        page = self.client.get(self.template)
        sections = editor_text(page)
        sections[0]['clauses'][0]['text'] = 'Yangi shart'
        self.client.post(self.template, {'version': page.context['version'], 'sections': json.dumps(sections)})
        self.assertEqual(self.stored(), [NAME, TOTAL])

    def test_previews_show_the_table_and_save_nothing(self):
        contract = self.create()
        for name, args, url in (('preview_template', self.department.pk, self.template),
                                ('preview_context', contract.pk, self.editor(contract))):
            preview = self.save([NAME, TOTAL], url, reverse(f'contracts:{name}', args=[args]))
            self.assertEqual([column.title for column in preview.context['table'].columns], ['Маҳсулот', 'Жами'])
            self.assertEqual(len(preview.context['table'].rows), 1 if url == self.template else 2)
        contract.refresh_from_db()
        self.assertIsNone(contract.columns)
        self.assertFalse(ContractTemplate.objects.exists())

    def test_the_log(self):
        ActivityLog.objects.all().delete()
        self.save([NAME, TOTAL])
        self.assertEqual([(field, new) for field, _old, new in ActivityLog.objects.get().changes], [('columns', 'Маҳсулот, Жами')])
        self.save([NAME, TOTAL])  # nothing changed
        self.assertEqual(ActivityLog.objects.count(), 1)
        UserProfile.objects.filter(user=self.user).update(role='superadmin')
        self.assertContains(self.client.get(reverse('users:activity')), 'Jadval ustunlari')

    def test_every_kind_of_data_has_a_name_in_the_editor(self):
        self.assertEqual(set(NAMES), set(COLUMNS))
        data = self.client.get(self.template).context['columns']['data']
        self.assertEqual({row['key']: row['sample'] for row in data}['cost_net'], '3\u00a0000\u00a0000.00')
