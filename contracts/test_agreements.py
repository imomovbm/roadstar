"""Additional agreements: the new product table, what is in force, and what the site counts."""
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from contracts.agreements import compare_goods, goods_before
from contracts.models import ActivityLog, Agreement, ContractNew
from contracts.test_documents import DocumentTestCase, plain
from products.models import Mahsulot
from users.models import Department, UserProfile

SAME = {'product[]': ['2', '2'], 'cost[]': ['1 000 000', '2 500 000'], 'amount[]': ['2', '1'], 'note[]': ['', '']}
MORE = {**SAME, 'amount[]': ['5', '1'], 'note[]': ['oq', '']}  # 4 500 000 -> 7 500 000


class AgreementTestCase(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.labo = Mahsulot.objects.create(pk=3, item_name='Labo', category='1', measurement='1')
        self.contract = self.create()

    def agree(self, agreement=None, **data):
        args = [self.contract.pk] + ([agreement.pk] if agreement else [])
        url = reverse('contracts:edit_additional' if agreement else 'contracts:add_additional', args=args)
        return self.client.post(url, data, follow=True)

    def last(self):
        self.contract = ContractNew.objects.get(pk=self.contract.pk)
        return self.contract.agreement.filter(deleted=False).order_by('-pk').first()

    def remove(self, agreement):
        return self.client.post(reverse('contracts:delete_additional', args=[self.contract.pk, agreement.pk]), follow=True)

    def table(self, page):
        return [[plain(cell.text) for cell in row] for row in page.context['text']['table'].rows]


class ProductTableTests(AgreementTestCase):
    def test_form_starts_with_the_table_of_the_contract(self):
        page = self.client.get(reverse('contracts:add_additional', args=[self.contract.pk]))
        self.assertEqual([(row['id'], row['cost'], row['amount']) for row in page.context['rows']], [(2, 1_000_000, 2), (2, 2_500_000, 1)])
        html = page.content.decode()
        self.assertLess(html.index('id="item-container"'), html.index('class="clause-change"'))
        self.assertNotIn(1, [product['id'] for product in page.context['products']])

    def test_new_quantity_price_and_product(self):
        page = self.agree(**{'product[]': ['2', '3'], 'cost[]': ['1000000', '700000'], 'amount[]': ['4', '2'], 'note[]': ['oq', '']})
        agreement = self.last()
        self.assertEqual((agreement.code, agreement.summ), (1, 5_400_000))
        rows = self.table(page)
        self.assertEqual([row[1] for row in rows], ['Damas <2024> & Labo oq', 'Labo'])
        self.assertEqual([(row[5], row[6], row[-1]) for row in rows],
                         [('4', '1 000 000.00', '4 000 000.00'), ('2', '700 000.00', '1 400 000.00')])
        text = plain(page.content.decode())
        self.assertIn('суммаси 4 500 000.00 сўмдан <b>5 400 000.00</b> сўмга ўзгартирилсин', text)
        self.assertIn('1-жадвалига (маҳсулотлар рўйхати, миқдори ва нархи) ўзгартириш киритиш', text)
        self.assertNotIn('пунктларига', text)

    def test_the_contract_stays_as_it_was_signed(self):
        before = self.pdf(self.contract)
        self.agree(**MORE)
        self.last()
        self.assertEqual((self.contract.summ, self.contract.current_summ), (4_500_000, 7_500_000))
        self.assertEqual([(row.amount, row.note) for row in self.contract.contract_items.order_by('pk')], [(2, ''), (1, '')])
        self.assertEqual(self.pdf(self.contract), before)

    def test_unchanged_table_is_left_out(self):
        self.assertContains(self.agree(**SAME), 'Hech narsa o&#x27;zgarmadi')
        self.assertFalse(Agreement.objects.exists())
        page = self.agree(**SAME, text_2_1='Yangi matn')
        self.assertFalse(self.last().changes_goods)
        self.assertNotIn('table', page.context['text'])
        self.assertContains(page, '2.1 пунктларига ва реквизитларига')
        self.assertIsNone(self.contract.goods_agreement)

    def test_table_and_points_together_in_every_file(self):
        self.agree(**MORE, text_3_1='Yangi matn', text_2_1='Yana biri')
        agreement = self.last()
        self.client.get(reverse('contracts:public_agreement', args=[self.contract.pk, agreement.pk]))
        self.contract.refresh_from_db()
        pdf = ' '.join(self.pdf(self.contract, 'agreement_pdf', agreement.pk))
        word = self.document('agreement_docx', self.contract.public_token, agreement.pk)
        rows = [[plain(cell.text) for cell in row.cells] for row in word.tables[0].rows]
        self.assertEqual([row[5] for row in rows], ['Миқдори', '5', '1', ''])
        self.assertEqual(rows[-1][-1], '7 500 000.00')
        for text in (pdf, plain(' '.join(paragraph.text for paragraph in word.paragraphs))):
            self.assertIn('ва 2.1, 3.1 пунктларига ўзгартириш', text)
            self.assertIn('етти миллион беш юз минг сўм', text)
            self.assertIn('4 500 000.00 сўмдан', text)
            self.assertIn('ажралмас қисми', text)
        points = [paragraph.text for paragraph in word.paragraphs if paragraph.text[:4] in ('2.1.', '3.1.')]
        self.assertEqual(points, ['2.1. Yana biri', '3.1. Yangi matn'])
        self.assertEqual(self.filename('agreement_docx', self.contract.public_token, agreement.pk), '1-1 A&B -MCHJ-.docx')

    def test_same_sum_is_not_called_a_change(self):
        page = self.agree(**{**SAME, 'product[]': ['3', '2']})
        self.assertNotContains(page, 'ўзгартирилсин')
        self.assertEqual(self.table(page)[0][1], 'Labo')

    def test_wrong_product_and_too_large_numbers(self):
        for wrong in ({'product[]': ['999', '2']}, {'cost[]': ['9' * 30, '1']}, {'amount[]': ['9' * 20, '1']}):
            page = self.agree(**{**SAME, **wrong})
            self.assertEqual(page.status_code, 200)
            self.assertFalse(Agreement.objects.exists(), wrong)

    def test_typed_values_survive_an_error(self):
        page = self.agree(**{**MORE, 'cost[]': ['9' * 30, '1'], 'note[]': ['oq', 'qora']}, text_2_1='Yozilgan matn')
        self.assertEqual([row['note'] for row in page.context['rows']], ['oq', 'qora'])
        self.assertContains(page, 'data-name="text_2_1"')
        self.assertContains(page, 'Yozilgan matn')

    def test_compare_goods(self):
        self.agree(**{'product[]': ['2', '3'], 'cost[]': ['1000000', '5'], 'amount[]': ['3', '1'], 'note[]': ['', '']})
        changes = compare_goods(goods_before(self.contract, self.last()), goods_before(self.contract), None)
        self.assertEqual([(c['name'], c['old'] and c['old'].amount, c['new'] and c['new'].amount) for c in changes],
                         [('Damas <2024> & Labo', 2, 3), ('Labo', None, 1), ('Damas <2024> & Labo', 1, None)])


    def test_own_columns_of_the_contract(self):
        year, colour = 'a' * 12, 'b' * 12
        self.contract.columns = [{'data': 'name', 'title': 'Товар'}, {'data': 'text', 'id': year, 'title': 'Йили'},
                                 {'data': 'text', 'id': colour, 'title': 'Ранги'}, {'data': 'total', 'title': 'Жами'}]
        self.contract.save()
        self.contract.contract_items.update(extra={year: '2025', colour: 'oq', 'c' * 12: 'a column that is gone'})
        page = self.client.get(reverse('contracts:add_additional', args=[self.contract.pk]))
        self.assertContains(page, f'name="extra-{year}[]"', count=3)  # two rows, and the empty one for a new product
        self.assertEqual(page.context['before'][0]['extras'], {f'extra-{year}[]': '2025', f'extra-{colour}[]': 'oq'})
        typed = {**SAME, f'extra-{year}[]': ['2025', '2025'], f'extra-{colour}[]': ['oq', 'oq']}
        self.assertContains(self.agree(**typed), 'Hech narsa o&#x27;zgarmadi')

        page = self.agree(**{**typed, f'extra-{year}[]': ['2026', '2025']})
        self.assertEqual([row[1:3] for row in self.table(page)], [['2026', 'oq'], ['2025', 'oq']])
        self.assertEqual([change['texts'] for change in page.context['changes']], [[('Йили', '2025', '2026')]])
        self.assertContains(page, 'Йили: <s>2025</s> 2026')
        agreement = self.last()
        self.client.get(reverse('contracts:public_agreement', args=[self.contract.pk, agreement.pk]))
        self.contract.refresh_from_db()
        word = self.document('agreement_docx', self.contract.public_token, agreement.pk)
        self.assertEqual([cell.text for cell in word.tables[0].rows[0].cells], ['Товар', 'Йили', 'Ранги', 'Жами'])
        self.assertIn('2026', ' '.join(self.pdf(self.contract, 'agreement_pdf', agreement.pk)))


class OrderOfAgreementsTests(AgreementTestCase):
    def test_the_next_one_starts_from_the_last(self):
        self.agree(**MORE, text_2_1='Birinchi')
        page = self.client.get(reverse('contracts:add_additional', args=[self.contract.pk]))
        self.assertEqual([row['amount'] for row in page.context['rows']], [5, 1])
        self.assertContains(page, '>Birinchi</div>')
        self.assertContains(self.agree(**MORE), 'Hech narsa o&#x27;zgarmadi')
        page = self.agree(**{**MORE, 'amount[]': ['6', '1']})
        self.assertIn('7 500 000.00 сўмдан <b>8 500 000.00</b>', plain(page.content.decode()))
        self.assertEqual((self.last().code, self.contract.current_summ), (2, 8_500_000))
        self.agree(text_2_1='Uchinchi')  # without a table: the second one stays in force
        self.assertEqual((self.last().code, self.contract.goods_agreement.code), (3, 2))

    def test_only_the_last_one_can_be_changed_or_deleted(self):
        self.agree(**MORE)
        first = self.last()
        self.agree(text_2_1='Ikkinchi')
        second = self.last()
        self.assertContains(self.agree(first, **SAME), 'Faqat oxirgi kelishuvni')
        self.assertContains(self.remove(first), 'Faqat oxirgi kelishuvni')
        self.assertEqual(self.last(), second)
        self.assertNotContains(self.client.get(reverse('contracts:additional', args=[self.contract.pk, first.pk])), '/edit/')

        page = self.agree(second, **{**MORE, 'amount[]': ['1', '1']}, text_2_2='Yangi')
        self.assertEqual((self.last(), self.contract.goods_agreement), (second, second))
        self.assertEqual([number for number, _text in page.context['text']['points']], ['2.2'])
        self.agree(second, **MORE, text_2_2='Yangi')  # the table of the first one again
        self.assertEqual((self.last().changes_goods, second.items.count()), (False, 0))

        self.remove(second)
        self.assertEqual((self.last(), self.contract.current_summ), (first, 7_500_000))
        self.remove(first)
        self.assertEqual((self.last(), self.contract.current_summ), (None, 4_500_000))
        self.agree(text_2_1='Yana')
        self.assertEqual(self.last().code, 3)  # a deleted agreement keeps its number

    def test_which_contracts(self):
        url = reverse('contracts:add_additional', args=[self.contract.pk])
        ContractNew.objects.update(done_deal=True)  # signed: this is what agreements are for
        self.assertContains(self.detail(self.contract), url)
        self.agree(**MORE)
        agreement = self.last()
        ContractNew.objects.update(canceled=True)
        self.assertNotContains(self.detail(self.contract), url)
        self.assertContains(self.agree(**SAME), 'bekor qilingan')
        self.remove(agreement)
        self.assertEqual(self.last(), agreement)

    def test_signed_contract_keeps_its_closing_day(self):
        day = timezone.now() - timezone.timedelta(days=9)
        ContractNew.objects.update(done_deal=True, updated_at=day)
        self.agree(**MORE)
        self.last()
        self.assertEqual(self.contract.updated_at, day)

    def test_other_organisations_and_visitors(self):
        other = Department.objects.create(department_name='Boshqa')
        UserProfile.objects.get().departments.add(other)
        self.agree(**MORE)
        self.assertFalse(Agreement.objects.exists())
        self.client.logout()
        self.assertIn('login', self.agree(**MORE).redirect_chain[0][0])
        self.assertFalse(Agreement.objects.exists())


class TotalsTests(AgreementTestCase):
    def test_lists_and_the_home_page_count_the_new_sum(self):
        self.agree(**{'product[]': ['3'], 'cost[]': ['3000000'], 'amount[]': ['3'], 'note[]': ['']})
        self.create()  # 4 500 000, without an agreement
        page = self.client.get(reverse('contracts:index'))
        self.assertEqual(page.context['summ'], 13_500_000)
        self.assertContains(page, '9\u00a0000\u00a0000</b>')
        rows = list(load_workbook(self.excel()).active.values)
        self.assertEqual([row[6] for row in rows[1:3]], [4_500_000, 9_000_000])

        home = self.client.get(reverse('users:index'))
        self.assertEqual(home.context['totals']['month_summ'], 13_500_000)
        self.assertEqual(home.context['monthly'][-1]['summ'], 13_500_000)
        self.assertEqual([(row['name'], row['pieces'], row['summ']) for row in home.context['top_products']],
                         [('Labo', 3, 9_000_000), ('Damas <2024> & Labo', 3, 4_500_000)])
        self.assertEqual(home.context['sold'], {'pieces': 6, 'kinds': 2})

    def excel(self):
        from io import BytesIO
        return BytesIO(self.client.get(reverse('contracts:index'), {'export': 'xlsx'}).content)

    def test_list_does_not_ask_for_every_agreement(self):
        def queries():
            with self.assertNumQueries(self.count) if self.count else self.capture() as seen:
                self.client.get(reverse('contracts:index'))
            return len(seen)
        self.count = None
        self.agree(**MORE)
        self.count = queries()
        for _i in range(3):
            self.contract = self.create()
            self.agree(**MORE)
        queries()

    def capture(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        return CaptureQueriesContext(connection)

    def test_log(self):
        self.agree(**{**SAME, 'amount[]': ['5', '1']}, text_2_1='Eski')
        self.agree(self.last(), **{**SAME, 'amount[]': ['6', '1']}, text_2_1='Yangi')
        edited, created = ActivityLog.objects.filter(content_type__model='agreement').order_by('-pk')[:2]
        self.assertEqual((created.event, edited.event), ('create', 'edit'))
        self.assertIn(['summ', None, 7_500_000], created.changes)
        self.assertIn(['point 2.1', 'Eski', 'Yangi'], edited.changes)
        name = 'Damas <2024> & Labo: %s × 1\u00a0000\u00a0000'
        self.assertIn(['goods', name % 2, None], created.changes)
        self.assertEqual([change for change in edited.changes if change[0] == 'goods'],
                         [['goods', name % 5, None], ['goods', None, name % 6]])
