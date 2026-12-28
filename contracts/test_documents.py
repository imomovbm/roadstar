"""The PDF and Word files: their names, the table of products, and what both of them say."""
import re
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from urllib.parse import unquote

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document
from reportlab.platypus import Paragraph

from contracts.goods import COLUMNS, Line, contract_lines, goods_table, standard_columns
from contracts.models import ActivityLog, Agreement, AgreementContext, ContractItem, ContractNew
from contracts.paper import document_name, fit_columns, stringWidth
from contracts.tests import Fixtures
from products.models import Mahsulot
from users.models import Client_company, Client_Person

NOTE = 'Rangi oq & <b>VIN</b> X1'


def plain(text):
    return text.replace('\u00a0', ' ')


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class DocumentTestCase(Fixtures, TestCase):
    def file(self, name, *args):
        response = self.client.get(reverse(f'contracts:{name}', args=args))
        self.assertEqual(response.status_code, 200)
        return response

    def filename(self, name, *args):
        header = self.file(name, *args)['Content-Disposition']
        return unquote(re.search(r"filename(?:\*=utf-8''|=\")([^\"]+)", header)[1])

    def pdf(self, contract, name='pdf', *args):
        """The texts of a PDF, in their order."""
        with patch('contracts.paper.Paragraph', side_effect=Paragraph) as paragraph:
            self.file(name, contract.public_token, *args)
        return [plain(call.args[0]) for call in paragraph.call_args_list]

    def document(self, name, *args):
        return Document(BytesIO(self.file(name, *args).content))

    def word(self, contract):
        return self.document('docx', contract.public_token)

    def word_rows(self, contract):
        return [[plain(cell.text) for cell in row.cells] for row in self.word(contract).tables[0].rows]


class FileNameTests(DocumentTestCase):
    def test_number_and_client(self):
        contract = self.create(client_name='"BUXORO <AGRO>" MCHJ')
        self.assertEqual(self.filename('pdf', contract.public_token), '1 BUXORO -AGRO- MCHJ.pdf')
        self.assertEqual(self.filename('docx', contract.public_token), '1 BUXORO -AGRO- MCHJ.docx')
        self.client.logout()
        self.assertEqual(self.filename('public_contract_pdf', contract.public_token), '1 BUXORO -AGRO- MCHJ.pdf')

    def test_cyrillic_agreement_and_cancellation(self):
        contract = self.create(client_name='«Бухоро Агро» МЧЖ')
        agreement = Agreement.objects.create(contract=contract, code=2, is_public=True)
        self.assertEqual(self.filename('agreement_pdf', contract.public_token, agreement.pk), '1-2 Бухоро Агро МЧЖ.pdf')
        ContractNew.objects.filter(pk=contract.pk).update(canceled=True)
        self.assertEqual(self.filename('canceled_pdf', contract.public_token), '1 Бухоро Агро МЧЖ (bekor qilish).pdf')

    def test_unusual_names(self):
        self.assertEqual(document_name(ContractNew(code='41/AB'), 'pdf'), '41-AB.pdf')
        self.assertEqual(document_name(ContractNew(), 'pdf'), 'shartnoma.pdf')
        long = ContractNew(code='5', client_company=Client_company(client_name='А' * 150 + '\r\n'))
        self.assertLess(len(document_name(long, 'pdf').encode()), 255)

    def test_attachment_of_the_email(self):
        self.create()
        with patch('contracts.notifications.EskizSMS'):
            call_command('send_notifications', verbosity=0)
        self.assertEqual(mail.outbox[0].attachments[0][0], '1 A&B -MCHJ-.pdf')


class NoteTests(DocumentTestCase):
    def test_note_stands_after_the_name_everywhere(self):
        contract = self.create(**{'note[]': [NOTE, '']})
        self.assertEqual(list(contract.contract_items.order_by('pk').values_list('note', flat=True)), [NOTE, ''])
        name = 'Damas <2024> & Labo'
        escaped = 'Damas &lt;2024&gt; &amp; Labo Rangi oq &amp; &lt;b&gt;VIN&lt;/b&gt; X1'
        self.assertContains(self.detail(contract), f'>{escaped}</td>')
        self.assertContains(self.detail(contract), '>Damas &lt;2024&gt; &amp; Labo</td>')
        self.assertIn(escaped, self.pdf(contract))
        self.assertEqual([row[1] for row in self.word_rows(contract)[1:3]], [f'{name} {NOTE}', name])

    def test_note_is_edited_copied_and_logged(self):
        contract = self.create(**{'note[]': ['oq', '']})
        page = self.client.get(reverse('contracts:edit_contract_company', args=[contract.pk]))
        self.assertContains(page, 'name="note[]" value="oq"')
        copy = self.client.get(reverse('contracts:create_contract_company'), {'copy': contract.pk})
        self.assertContains(copy, 'name="note[]" value="oq"')
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]),
                         self.form(client_id=contract.client_company_id, **{'note[]': ['  qora \n', '']}))
        self.assertEqual([line.note for line in contract_lines(contract)], ['qora', ''])
        change = ActivityLog.objects.order_by('-pk').first().changes
        self.assertEqual([plain(text) for _field, old, new in change for text in (old, new) if text],
                         ['Damas <2024> & Labo (oq): 2 × 1 000 000', 'Damas <2024> & Labo (qora): 2 × 1 000 000'])

    def test_a_form_without_notes_and_a_very_long_note(self):
        self.assertEqual(self.create().contract_items.count(), 2)
        contract = self.create(**{'note[]': ['x' * 900, 'oq']})
        self.assertEqual([len(line.note) for line in contract_lines(contract)], [300, 2])
        self.pdf(contract)


class TableTests(DocumentTestCase):
    def test_pdf_word_and_page_show_the_same_table(self):
        contract = self.create()
        rows = self.word_rows(contract)
        self.assertEqual(rows[0], [column['title'] for column in standard_columns()])
        self.assertEqual(rows[1][5:], ['2', '1 000 000.00', '1 785 714.29', '12%', '214 285.71', '2 000 000.00'])
        self.assertEqual(rows[3], ['', 'ЖАМИ:', '', '', '', '', '', '4 017 857.15', '', '482 142.85', '4 500 000.00'])
        texts = self.pdf(contract)
        start = texts.index('№')
        escape = lambda text: text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        self.assertEqual(texts[start:start + 44], [escape(text) for row in rows for text in row])
        page = plain(self.detail(contract).content.decode())
        table = re.search(r'<table class="goods">.*?</table>', page, re.S)[0]
        self.assertEqual(re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', table), [escape(text) for row in rows for text in row])

    def test_lines_keep_the_order_they_were_typed_in(self):
        for pk in (3, 4):
            Mahsulot.objects.create(pk=pk, item_name=f'P{pk}', category='1')
        contract = self.create(**{'product[]': ['4', '2', '3', '2'], 'cost[]': ['1'] * 4, 'amount[]': ['1'] * 4})
        ContractItem.objects.filter(pk=contract.contract_items.order_by('pk').first().pk).update(amount=5)  # moves the row in the database
        self.assertEqual([row[1] for row in self.word_rows(contract)[1:5]],
                         ['P4', 'Damas <2024> & Labo', 'P3', 'Damas <2024> & Labo'])

    def test_chosen_columns(self):
        lines = [Line(name='Damas', note='oq', amount=2, cost=560), Line(name='Labo')]
        table = goods_table(lines, [{'data': 'name', 'title': 'Nomi'}, {'data': 'unit', 'title': 'Birligi'},
                                    {'data': 'gone'}, {'data': 'total'}])
        self.assertEqual([column.title for column in table.columns], ['Nomi', 'Birligi', 'Етказиш баҳоси ҚҚС билан'])
        self.assertEqual([[cell.text for cell in row] for row in table.rows], [['Damas oq', '', '1 120.00'.replace(' ', '\u00a0')], ['Labo', '', '0.00']])
        self.assertEqual([plain(cell.text) for cell in table.totals], ['ЖАМИ:', '', '1 120.00'])
        no_money = goods_table(lines, [{'data': 'number'}, {'data': 'name'}])
        self.assertEqual((no_money.totals, no_money.total), ([], 1120))
        self.assertEqual([plain(cell.text) for cell in goods_table(lines, [{'data': 'total'}]).totals], ['1 120.00'])
        self.assertEqual(goods_table([]).rows, [])

    def test_empty_product_fields(self):
        product = Mahsulot.objects.create(pk=9, category='1')
        contract = self.create()
        contract.contract_items.all().delete()
        ContractItem.objects.create(contract=contract, item=product)
        self.assertEqual(self.word_rows(contract)[1], ['1', '', '', '', '', '0', '0.00', '0.00', '12%', '0.00', '0.00'])
        self.pdf(contract)

    def test_numbers_and_words_are_not_cut(self):
        line = Line(name='SHACMAN X3000', code='08701001001000000', cypher_code='4780012345678', measurement='1',
                    amount=1200, cost=1_250_000_000)
        for columns in (standard_columns(), [{'data': data} for data in COLUMNS], [{'data': 'name'}]):
            table = goods_table([line], columns)
            size, widths = fit_columns(table, 527)
            self.assertAlmostEqual(sum(widths), 527, places=3)
            for head, cell, width in zip(table.columns, table.rows[0], widths):
                for font, words in (('TimesNewRomanBold', head.title), ('TimesNewRoman', cell.text)):
                    for word in words.split(' '):
                        self.assertLessEqual(stringWidth(word, font, size), width - 4, (word, len(columns)))

    def test_a_long_table_with_many_columns(self):
        contract = self.create(**{'product[]': ['2'] * 60, 'cost[]': ['1250000000'] * 60, 'amount[]': ['3'] * 60,
                                  'note[]': ['Juda uzun izoh ' * 20] * 60})
        ContractNew.objects.filter(pk=contract.pk).update(columns=[{'data': data} for data in COLUMNS])
        self.assertGreater(len(self.pdf(contract)), 60 * len(COLUMNS))
        self.assertEqual(len(self.word(contract).tables[0].rows), 62)


class TextTests(DocumentTestCase):
    def texts(self, contract):
        document = self.word(contract)
        cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        return ' '.join(self.pdf(contract)), '\n'.join([p.text for p in document.paragraphs] + cells)

    def test_one_pair_of_names_for_the_two_sides(self):
        contract = self.create()
        old, new = ('Бажарувчи', 'Буюртмачи', 'Ижрочи', 'Мижоз'), ('- “СОТУВЧИ” деб', '– “СОТИБ ОЛУВЧИ” деб', ', “СОТИБ ОЛУВЧИ” тўлайди', 'ва “СОТУВЧИ” қуйидаги')
        page = plain(self.detail(contract).content.decode())
        for text in (*self.texts(contract), page):
            for name in old:
                self.assertNotIn(name, text)
            for words in new:
                self.assertIn(words, text)
        # a contract from before keeps the words that were signed, also after it was edited
        ContractNew.objects.update(old_party_names=True)
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]),
                         self.form(client_id=contract.client_company_id, manager='Boshqa'))
        self.assertEqual(ContractNew.objects.get().manager, 'Boshqa')
        for text in self.texts(contract):
            for name in old:
                self.assertEqual(text.count(name), 1)

    def test_a_person_without_a_director(self):
        contract = self.create('person', pinfl_number='12345678901234', passport_number='AA1234567',
                               client_name='Sardor', head_of_company='', tin_number='')
        self.assertEqual(contract.client_person, Client_Person.objects.get())
        ContractNew.objects.get(pk=contract.pk).client_person.save()
        Client_Person.objects.update(head_of_company=None, address=None)
        for text in self.texts(contract):
            self.assertNotIn('None', text)
            self.assertEqual(text.count('номидан ҳаракат қилувчи директор'), 1)  # only of the seller
            self.assertIn('12345678901234', text)

    def test_yatt_without_inn_has_its_pinfl(self):
        contract = self.create('yatt', pinfl_number='12345678901234', passport_series='AB1234567', tin_number='')
        for text in self.texts(contract):
            self.assertIn('ЖШШИР', text)
            self.assertIn('AB1234567', text)

    def test_word_has_the_qr_code_and_the_page_numbers(self):
        document = self.word(self.create())
        self.assertEqual(len(document.inline_shapes), 1)
        self.assertIn('NUMPAGES', document.sections[0].footer.paragraphs[0]._p.xml)
        self.assertEqual(document.core_properties.title, 'Шартнома №1')
        # Word refuses a file whose elements are in the wrong order
        table = [child.tag.split('}')[1] for child in document.tables[0]._tbl.tblPr]
        self.assertLess(table.index('tblCellMar'), table.index('tblLook'))
        cell = [child.tag.split('}')[1] for child in document.tables[0].cell(0, 0)._tc.tcPr]
        self.assertLess(cell.index('shd'), cell.index('vAlign'))

    def test_canceled_contract_says_so(self):
        contract = self.create()
        self.assertNotIn('БЕКОР', ''.join(self.pdf(contract)))
        self.client.post(reverse('contracts:cancel', args=[contract.pk]))
        self.client.logout()  # the client opens the code that was printed before
        self.assertIn('ШАРТНОМА БЕКОР ҚИЛИНГАН', self.pdf(contract, 'public_contract_pdf'))

    def test_qr_code_does_not_move_the_date_of_a_cancellation(self):
        contract = self.create(is_public='')
        day = contract.updated_at - timedelta(days=3)
        ContractNew.objects.filter(pk=contract.pk).update(canceled=True, updated_at=day)
        self.client.get(reverse('contracts:public_contract', args=[contract.pk]))
        contract.refresh_from_db()
        self.assertTrue(contract.is_public and contract.public_token)
        self.assertEqual(contract.updated_at, day)

    def test_points_of_an_agreement_are_separated(self):
        contract = self.create()
        agreement = Agreement.objects.create(contract=contract, code=1, is_public=True)
        for number in ('2.1', '2.3'):
            AgreementContext.objects.create(agreement_num=agreement, paragraph_number=number, paragraph_text='Matn')
        self.assertIn('шартноманинг 2.1, 2.3 пунктларига', ' '.join(self.pdf(contract, 'agreement_pdf', agreement.pk)))
