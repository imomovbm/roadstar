"""The product table: its columns are chosen in the template of an organisation or in one contract."""
import json
from io import BytesIO

from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document

from contracts.columns import MAX_COLUMNS, NAMES
from contracts.goods import COLUMNS, standard_columns
from contracts.models import ActivityLog, ContractItem, ContractNew, ContractTemplate
from contracts.tests import Fixtures, editor_text
from users.models import UserProfile

COLOUR, YEAR = 'aaaaaaaaaaaa', 'bbbbbbbbbbbb'
NAME = {'data': 'name', 'title': 'Маҳсулот'}
TOTAL = {'data': 'total', 'title': 'Жами'}


def text(key, title):
    return {'data': 'text', 'id': key, 'title': title}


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
        self.assertRedirects(self.save([NAME, text(COLOUR, 'Ранги'), TOTAL]),
                             reverse('users:edit_department', args=[self.department.pk]))
        contract = self.create(**{f'extra-{COLOUR}[]': [' Оқ  <b>', '']})
        self.assertEqual(self.titles(contract), ['Маҳсулот', 'Ранги', 'Жами'])
        self.assertContains(self.detail(contract), 'Оқ &lt;b&gt;')
        self.assertEqual([row[1] for row in self.word_rows(contract)], ['Ранги', 'Оқ <b>', '', ''])
        self.assertEqual(self.client.get(reverse('contracts:pdf', args=[contract.public_token])).status_code, 200)
        self.assertEqual(list(contract.contract_items.order_by('pk').values_list('extra', flat=True)), [{COLOUR: 'Оқ <b>'}, {}])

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

    def test_what_the_form_asks_for(self):
        self.assertNotContains(self.client.get(reverse('contracts:create_contract_company')), 'name="extra-')
        self.save([NAME, text(COLOUR, 'Ранги'), text(YEAR, 'Йили')])
        form = self.client.get(reverse('contracts:create_contract_company'))
        self.assertContains(form, f'name="extra-{COLOUR}[]"', 2)  # the first row, and the one for new rows
        contract = self.create(**{f'extra-{COLOUR}[]': ['Оқ', 'Қора'], f'extra-{YEAR}[]': ['2024', '2025']})
        edit = reverse('contracts:edit_contract_company', args=[contract.pk])
        self.assertContains(self.client.get(edit), 'value="Қора"')
        self.assertContains(self.client.get(reverse('contracts:create_contract_company'), {'copy': contract.pk}), 'value="Қора"')

        # the contract keeps its own columns when the template has others now
        self.save([NAME, text(YEAR, 'Йили')])
        self.assertContains(self.client.get(edit), 'value="Қора"')
        copy = self.client.get(reverse('contracts:create_contract_company'), {'copy': contract.pk})
        self.assertNotContains(copy, 'value="Қора"')
        self.assertContains(copy, 'value="2025"')
        self.client.post(edit, self.form(**{'client_id': contract.client_company_id, f'extra-{COLOUR}[]': ['Кўк', 'x' * 400]}))
        extras = list(contract.contract_items.order_by('pk').values_list('extra', flat=True))
        self.assertEqual(extras, [{COLOUR: 'Кўк'}, {COLOUR: 'x' * 300}])

    def test_values_of_unknown_columns_are_not_kept(self):
        self.create(**{f'extra-{COLOUR}[]': ['Оқ', 'Қора']})
        self.assertFalse(ContractItem.objects.exclude(extra={}).exists())

    def test_a_row_without_a_product_does_not_shift_the_values(self):
        self.save([NAME, text(COLOUR, 'Ранги')])
        contract = self.create(**{
            'product[]': ['', '2'], 'cost[]': ['', '5'], 'amount[]': ['1', '1'], f'extra-{COLOUR}[]': ['Оқ', 'Қора']})
        self.assertEqual([item.extra for item in contract.contract_items.all()], [{COLOUR: 'Қора'}])

    def test_ids_of_own_columns(self):
        self.save([NAME, text(None, 'Ранги'), text(COLOUR, 'Йили'), text(COLOUR, 'VIN')])
        ids = [column['id'] for column in self.stored() if column['data'] == 'text']
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual(ids[1], COLOUR)
        self.save([NAME, text(ids[0], 'Туси')])  # renamed, the same column
        self.assertEqual(self.stored()[1], text(ids[0], 'Туси'))

    def test_wrong_columns_are_refused(self):
        many = [NAME, *(text(None, str(number)) for number in range(MAX_COLUMNS))]
        for wrong in ('', '{}', '[1]', '[]', [TOTAL], [NAME, NAME], [NAME, {'data': 'price', 'title': 'x'}], [NAME, {'data': 'total'}],
                      [NAME, {**TOTAL, 'title': ' '}], [NAME, {**TOTAL, 'title': 'x' * 101}], many):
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
        self.save([NAME, text(COLOUR, 'Ранги')])
        contract = self.create(**{f'extra-{COLOUR}[]': ['Оқ', ''], 'note[]': ['2024', '']})
        rows = [new for field, _old, new in ActivityLog.objects.filter(object_id=contract.pk, event='create').get().changes if field == 'goods']
        self.assertTrue(rows[0].startswith('Damas <2024> & Labo (2024, Оқ): 2 × '), rows)
        UserProfile.objects.filter(user=self.user).update(role='superadmin')
        self.assertContains(self.client.get(reverse('users:activity')), 'Jadval ustunlari')

    def test_every_kind_of_data_has_a_name_in_the_editor(self):
        self.assertEqual(set(NAMES), set(COLUMNS))
        data = self.client.get(self.template).context['columns']['data']
        self.assertEqual({row['key']: row['sample'] for row in data}['cost_net'], '3\u00a0000\u00a0000.00')
