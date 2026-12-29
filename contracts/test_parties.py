"""The last section with the details of the two sides: its heading and lines come from the template or the contract."""
import json
from io import BytesIO
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document
from reportlab.platypus import Paragraph

from contracts.models import ActivityLog, Agreement, ContractTemplate
from contracts.parties import HEADING, LINES, parties, standard_parties
from contracts.tests import Fixtures, editor_text
from users.models import UserProfile

PHONE, ADDRESS = {'data': 'phone', 'title': 'Телефон рақами'}, {'data': 'address', 'title': 'Манзил'}
OWN = {'heading': 'РЕКВИЗИТЛАР', 'lines': [PHONE, ADDRESS]}
CLIENT = ['Телефон рақами: +998901234567', 'Манзил: Buxoro']


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class PartiesTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.template = reverse('contracts:template', args=[self.department.pk])

    def save(self, value, url=None, to=None):
        """Sends the points editor with this last section, and the rest as it is."""
        url = url or self.template
        page = self.client.get(url)
        return self.client.post(to or url, {
            'version': page.context['version'], 'sections': json.dumps(editor_text(page)),
            'parties': value if isinstance(value, str) else json.dumps(value)})

    def editor(self, contract):
        return reverse('contracts:context', args=[contract.pk])

    def client_lines(self, contract):
        return [f'{label}: {value}' for label, value in parties(contract)[1]['details']]

    def word(self, name, *args):
        document = Document(BytesIO(self.client.get(reverse(f'contracts:{name}', args=args)).content))
        return [p.text for p in document.paragraphs], [p.text for p in document.tables[-1].rows[1].cells[1].paragraphs]

    def pdf(self, name, *args):
        with patch('contracts.paper.Paragraph', side_effect=Paragraph) as paragraph:
            self.assertEqual(self.client.get(reverse(f'contracts:{name}', args=args)).status_code, 200)
        return [call.args[0] for call in paragraph.call_args_list]

    def test_new_contracts_get_the_section_of_the_template(self):
        before = self.create()
        self.assertRedirects(self.save(OWN), reverse('users:edit_department', args=[self.department.pk]))
        contract = self.create()
        page = self.detail(contract)
        self.assertContains(page, '<h3>6. РЕКВИЗИТЛАР</h3>')
        self.assertContains(page, '<b>Телефон рақами:</b> +998901234567')
        self.assertNotContains(page, 'ИНН:')
        texts, lines = self.word('docx', contract.public_token)
        self.assertIn('6. РЕКВИЗИТЛАР', texts)
        self.assertEqual(lines, CLIENT)
        pdf = self.pdf('pdf', contract.public_token)
        self.assertIn('6. РЕКВИЗИТЛАР', pdf)
        self.assertIn("<font name='TimesNewRomanBold'>Телефон рақами:</font> +998901234567", pdf)
        self.assertFalse([text for text in pdf if 'ИНН:' in text])

        self.assertIsNone(before.parties)
        self.assertContains(self.detail(before), f'6. {HEADING}')
        self.assertEqual(self.client_lines(before), [
            'Адрес: Buxoro', 'ИНН: 123456789', 'Хисоб рақам: 2020', 'Банк: Bank', 'МФО: 00123', 'Тел: +998901234567'])

    def test_the_section_of_one_contract_and_of_its_agreements(self):
        contract, other = self.create(), self.create()
        agreement = Agreement.objects.create(contract=contract, code=1, is_public=True)
        self.assertRedirects(self.save(OWN, self.editor(contract)), reverse('contracts:detail', args=[contract.pk]))
        contract.refresh_from_db()
        self.assertEqual(contract.parties, OWN)
        self.assertFalse(ContractTemplate.objects.exists())
        page = self.client.get(reverse('contracts:additional', args=[contract.pk, agreement.pk]))
        self.assertContains(page, '<h3>РЕКВИЗИТЛАР</h3>')
        texts, lines = self.word('agreement_docx', contract.public_token, agreement.pk)
        self.assertIn('РЕКВИЗИТЛАР', texts)
        self.assertEqual(lines, CLIENT)
        self.assertIn('РЕКВИЗИТЛАР', self.pdf('agreement_pdf', contract.public_token, agreement.pk))
        self.assertEqual(len(self.client_lines(other)), 6)

        self.save(standard_parties(), self.editor(contract))
        contract.refresh_from_db()
        self.assertIsNone(contract.parties)

    def test_a_side_shows_only_what_it_can_have(self):
        everything = {'heading': 'Х', 'lines': [{'data': data, 'title': data} for data in LINES]}
        self.save(everything)
        labels = lambda contract: [[label for label, _value in side['details']] for side in parties(contract)]
        company = self.create()
        self.assertEqual(labels(company), [
            ['address', 'tin', 'account', 'bank', 'mfo', 'phone', 'email', 'head'],
            ['address', 'tin', 'account', 'bank', 'mfo', 'phone', 'email', 'head']])
        person = self.create('person', pinfl_number='12345678901234', passport_number='AA1234567', client_name='Sardor',
                             head_of_company='', tin_number='', email='')
        self.assertEqual(labels(person)[1], ['address', 'pinfl', 'passport', 'phone'])
        self.assertEqual(parties(person)[1]['head'], 'Sardor')
        trader = self.create('yatt', pinfl_number='12345678901235', passport_series='AB7654321', tin_number='', email='')
        self.assertEqual(labels(trader)[1], ['address', 'pinfl', 'passport', 'account', 'bank', 'mfo', 'phone', 'head'])

    def test_the_editor_and_its_sample(self):
        contract = self.create()
        self.save(OWN)
        shown = self.client.get(self.editor(contract)).context['parties']
        self.assertEqual((shown['now'], shown['standard']), (standard_parties(), OWN))
        self.assertEqual(shown['sides'][1]['values']['phone'], '+998901234567')
        shown = self.client.get(self.template).context['parties']
        self.assertEqual((shown['now'], shown['standard']), (OWN, standard_parties()))
        self.assertEqual(set(shown['sides'][1]['values']), set(LINES))  # every line can be seen in the template
        self.assertEqual(shown['sides'][0]['values']['tin'], '300000000')
        self.assertContains(self.client.get(self.template), '>РЕКВИЗИТЛАР</textarea>')

    def test_previews_save_nothing(self):
        contract = self.create()
        for name, pk, url in (('preview_template', self.department.pk, self.template), ('preview_context', contract.pk, self.editor(contract))):
            preview = self.save(OWN, url, reverse(f'contracts:{name}', args=[pk]))
            self.assertContains(preview, '6. РЕКВИЗИТЛАР')
            self.assertContains(preview, '<b>Манзил:</b>', 2)
        contract.refresh_from_db()
        self.assertIsNone(contract.parties)
        self.assertFalse(ContractTemplate.objects.exists())

    def test_names_are_text_and_not_html(self):
        self.save({'heading': '<i>Х</i>', 'lines': [{'data': 'phone', 'title': '<b>Тел & факс</b>'}]})
        contract = self.create()
        self.assertContains(self.detail(contract), '&lt;b&gt;Тел &amp; факс&lt;/b&gt;:')
        self.assertIn('6. &lt;i&gt;Х&lt;/i&gt;', self.pdf('pdf', contract.public_token))
        self.assertEqual(self.word('docx', contract.public_token)[1], ['<b>Тел & факс</b>: +998901234567'])

    def test_wrong_sections_are_refused(self):
        for wrong in ('', '[]', '{}', 'null', '{"heading": "A"}', {**OWN, 'heading': ' '}, {**OWN, 'heading': 'x' * 501}, {**OWN, 'lines': []},
                      {**OWN, 'lines': [PHONE, PHONE]}, {**OWN, 'lines': [{'data': 'password', 'title': 'x'}]},
                      {**OWN, 'lines': [{'data': 'phone', 'title': ''}]}, {**OWN, 'lines': 'x'}, {**OWN, 'lines': None}):
            self.assertContains(self.save(wrong), 'alert-danger')
            self.assertEqual(self.save(wrong, to=reverse('contracts:preview_template', args=[self.department.pk])).status_code, 400)
        self.assertFalse(ContractTemplate.objects.exists())

    def test_somebody_else_changed_it_and_a_page_from_before(self):
        page = self.client.get(self.template)
        self.save(OWN)
        data = {'sections': json.dumps(editor_text(page)), 'version': page.context['version'], 'parties': json.dumps(standard_parties())}
        answer = self.client.post(self.template, data)
        self.assertContains(answer, 'boshqa xodim')
        self.assertEqual(answer.context['parties']['now'], standard_parties())
        page = self.client.get(self.template)
        sections = editor_text(page)
        sections[0]['clauses'][0]['text'] = 'Yangi shart'
        self.client.post(self.template, {'version': page.context['version'], 'sections': json.dumps(sections)})
        self.assertEqual(ContractTemplate.objects.get().parties, OWN)

    def test_the_log(self):
        ActivityLog.objects.all().delete()
        self.save(OWN)
        self.save(OWN)  # nothing changed
        self.assertEqual([(field, new) for field, _old, new in ActivityLog.objects.get().changes],
                         [('parties', 'РЕКВИЗИТЛАР: Телефон рақами, Манзил')])
        UserProfile.objects.filter(user=self.user).update(role='superadmin')
        self.assertContains(self.client.get(reverse('users:activity')), 'Tomonlar rekvizitlari')
