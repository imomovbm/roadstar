"""What a contract allows when it is open, closed, cancelled or deleted, and what the server refuses to save."""
import threading

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from contracts.models import ActivityLog, Agreement, ContractNew
from contracts.services import parse_decimal
from contracts.test_agreements import MORE, SAME, AgreementTestCase
from contracts.tests import Fixtures
from products.models import Mahsulot
from users.models import Client_Person


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class StateTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.create()
        self.contract.notifications.all().delete()

    def press(self, name):
        return self.client.post(reverse(f'contracts:{name}', args=[self.contract.pk]), follow=True)

    def state(self, **fields):
        ContractNew.objects.filter(pk=self.contract.pk).update(**fields)

    def mails(self):
        return [mail.body.rsplit(' ', 2)[-2:] for mail in self.contract.notifications.order_by('pk')]

    def now(self):
        contract = ContractNew.objects.get(pk=self.contract.pk)
        return contract.done_deal, contract.canceled, contract.deleted

    def test_a_second_click_sends_no_second_mail(self):
        self.press('close')
        self.assertContains(self.press('close'), '1-shartnoma avval yopilgan.')
        self.assertEqual(self.mails(), [['muvaffaqiyatli', 'tasdiqlandi.']])
        self.press('cancel')
        self.assertContains(self.press('cancel'), '1-shartnoma avval bekor qilingan.')
        self.assertEqual(self.mails()[1:], [['bekor', 'qilindi.']])

    def test_cancelled_contract_cannot_be_confirmed(self):
        self.press('cancel')
        self.assertContains(self.press('close'), 'avval bekor qilingan')
        self.assertEqual(self.now(), (False, True, False))
        self.assertEqual(len(self.mails()), 1)

    def test_deleted_contract_stays_as_it_is(self):
        self.press('delete')
        for name in ('close', 'cancel', 'delete'):
            page = self.press(name)
            self.assertRedirects(page, reverse('contracts:index'))
            self.assertContains(page, '1-shartnoma o&#x27;chirilgan.')
        self.assertEqual(self.now(), (False, False, True))
        self.assertEqual(self.mails(), [])

    def test_only_an_open_contract_can_be_edited(self):
        url = reverse('contracts:edit_contract_company', args=[self.contract.pk])
        for fields in ({'canceled': True}, {'canceled': False, 'done_deal': True}):
            self.state(**fields)
            for page in (self.client.get(url, follow=True), self.client.post(url, self.form(**MORE), follow=True)):
                self.assertContains(page, "1-shartnoma ochiq emas, uni o&#x27;zgartirib bo&#x27;lmaydi.")
        self.state(done_deal=False, deleted=True)
        self.assertEqual([self.client.get(url).status_code, self.client.post(url, self.form(**MORE)).status_code], [404, 404])
        self.assertEqual(ContractNew.objects.get().summ, 4_500_000)

    def test_mail_names_the_sum_in_force(self):
        self.client.post(reverse('contracts:add_additional', args=[self.contract.pk]), MORE)
        self.press('close')
        self.assertIn("7500000 so'mli", self.contract.notifications.get().body)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class SameMomentTests(Fixtures, TransactionTestCase):
    def test_two_people_close_a_contract_at_once(self):
        contract = self.create()
        contract.notifications.all().delete()
        start = threading.Barrier(2)

        def close():
            client = Client()
            client.force_login(User.objects.get())
            start.wait()
            client.post(reverse('contracts:close', args=[contract.pk]))
            connection.close()

        threads = [threading.Thread(target=close) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(contract.notifications.count(), 1)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class GoodsTests(Fixtures, TestCase):
    def refuse(self, words, **changes):
        page = self.client.post(reverse('contracts:create_contract_company'), self.form(**changes), follow=True)
        self.assertContains(page, words)
        self.assertFalse(ContractNew.objects.exists())

    def test_a_contract_needs_real_goods(self):
        self.refuse('Shartnomaga kamida bitta mahsulot', **{'product[]': [], 'cost[]': [], 'amount[]': []})
        for amount, cost in (('-3', '100'), ('0', '100'), ('', '100'), ('2', '-100')):
            self.refuse('soni kamida 1', **{'product[]': ['2'], 'cost[]': [cost], 'amount[]': [amount]})
        self.refuse("Ma&#x27;lumotlarni saqlab bo&#x27;lmadi", **{'product[]': ['2'], 'cost[]': ['9' * 30], 'amount[]': ['1']})

    def test_sum_and_table_agree(self):
        contract = self.create(**{'product[]': ['2'], 'cost[]': ['100.50'], 'amount[]': ['3']})
        self.assertEqual((contract.contract_items.get().cost, contract.summ), (101, 303))

    def test_a_number_that_would_fill_the_memory(self):
        self.assertEqual([parse_decimal(text) for text in ('1e999999999', 'NaN', '-5', '1.5')], [0, 0, -5, parse_decimal('1.5')])

    def test_placeholder_is_offered_only_where_it_was_chosen(self):
        def offered(name, *args):
            return [product['id'] for product in self.client.get(reverse(f'contracts:{name}', args=args)).context['products']]

        contract = self.create()
        self.assertEqual(offered('create_contract_company'), [2])
        self.assertEqual(offered('edit_contract_company', contract.pk), [2])
        contract.contract_items.update(item=1)
        self.assertEqual(offered('edit_contract_company', contract.pk), [2, 1])

    def test_strange_address(self):
        for address in ('?copy=²', '?copy=99999999999999999999', '?client=²'):
            self.assertEqual(self.client.get(reverse('contracts:create_contract_company') + address).status_code, 200)

    def test_known_person_gets_the_phone_typed_now(self):
        number = '12345678901234'
        self.create('person', pinfl_number=number, passport_number='AA1234567', phone_number='+998900000001')
        contract = self.create('person', pinfl_number=number, passport_number='', phone_number='+998900000002', tin_number='')
        person = Client_Person.objects.get()
        self.assertEqual((person.phone_number, person.passport_number, person.tin_number), ('+998900000002', 'AA1234567', '123456789'))
        self.assertEqual(contract.notifications.get(channel='sms').recipient, '+998900000002')


class AgreementStateTests(AgreementTestCase):
    def test_saving_without_a_change_is_not_an_edit(self):
        self.agree(**MORE, text_2_1='Yangi matn')
        before = ActivityLog.objects.count()
        self.agree(self.last(), **MORE, text_2_1='Yangi matn')
        self.assertEqual(ActivityLog.objects.count(), before)
        self.agree(self.last(), **MORE, text_2_1='Boshqa matn')
        self.assertEqual(ActivityLog.objects.count(), before + 1)

    def test_impossible_goods_are_refused(self):
        page = self.agree(**{**MORE, 'amount[]': ['-5', '1']})
        self.assertContains(page, 'soni kamida 1')
        self.assertFalse(Agreement.objects.exists())

    def test_cancelled_contract_is_stamped_on_the_agreement_too(self):
        self.agree(**MORE)
        url = reverse('contracts:additional', args=[self.contract.pk, self.last().pk])
        self.assertNotContains(self.client.get(url), 'class="stamp"')
        ContractNew.objects.update(canceled=True)
        self.assertContains(self.client.get(url), 'class="stamp"')
        self.assertIn('ШАРТНОМА БЕКОР ҚИЛИНГАН', self.pdf(self.contract, 'agreement_pdf', self.last().pk))

    def test_home_page_does_not_count_the_placeholder(self):
        self.agree(**{**SAME, 'amount[]': ['3', '1']})
        self.last().items.filter(amount=1).update(item=Mahsulot.objects.get(pk=1))
        page = self.client.get(reverse('users:index'))
        self.assertEqual(page.context['sold'], {'pieces': 3, 'kinds': 1})
