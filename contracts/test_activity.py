"""The log of who created, changed or deleted what. It fills itself, see activity.py."""
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import DatabaseError, connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from contracts import activity
from contracts.models import ActivityLog, ContractNew, SavedClause
from contracts.tests import Fixtures, editor_text
from products.models import Mahsulot
from users.models import Client_company, Client_Person, Department, DidoxSettings, UserProfile


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class ActivityTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.user.first_name, self.user.last_name = 'Ali', 'Valiyev'
        self.user.save()
        ActivityLog.objects.all().delete()

    def label(self, number):
        return f'№ {number}, "A&B" <MCHJ>'

    def log(self, model=None):
        """[(event, label, changes)] since the last look, oldest first."""
        rows = ActivityLog.objects.order_by('pk')
        if model:
            rows = rows.filter(content_type=ContentType.objects.get_for_model(model))
        found = [(row.event, row.label, row.changes) for row in rows]
        ActivityLog.objects.all().delete()
        return found

    def test_new_contract(self):
        self.create()
        entries = ActivityLog.objects.order_by('pk')
        self.assertEqual([(e.content_type.model, e.event) for e in entries], [('client_company', 'create'), ('contractnew', 'create')])
        for entry in entries:
            self.assertEqual((entry.author, entry.author_name, entry.department), (self.user, 'Ali Valiyev', self.department))
        changes = {row[0]: row[2] for row in entries[1].changes}
        self.assertEqual((entries[1].label, changes['code'], changes['summ'], changes['client_company']),
                         (self.label('1'), '1', 4500000, '"A&B" <MCHJ>'))
        self.assertEqual([row[2] for row in entries[1].changes if row[0] == 'goods'],
                         ['Damas <2024> & Labo: 2 × 1\u00a0000\u00a0000', 'Damas <2024> & Labo: 1 × 2\u00a0500\u00a0000'])

    def test_edited_contract(self):
        contract = self.create()
        self.log()
        client = {'client_id': contract.client_company_id}
        edit = lambda **changes: self.client.post(
            reverse('contracts:edit_contract_company', args=[contract.pk]), self.form(**client, **changes))
        edit()
        self.assertEqual(self.log(), [])  # saved without a change
        edit(manager='Yangi', **{'product[]': ['2', '2'], 'cost[]': ['1000000', '2500000'], 'amount[]': ['3', '1']})
        self.assertEqual(self.log(), [('edit', self.label('1'), [
            ['summ', 4500000, 5500000], ['manager', 'Menejer', 'Yangi'],
            ['goods', 'Damas <2024> & Labo: 2 × 1\u00a0000\u00a0000', None],
            ['goods', None, 'Damas <2024> & Labo: 3 × 1\u00a0000\u00a0000'],
        ])])

    def test_steps_of_a_contract(self):
        contract = self.create(is_public='false')
        self.log()
        for name, method, expected in (
            ('public_contract', self.client.get, ('edit', self.label('1'), [['is_public', False, True]])),
            ('close', self.client.post, ('close', self.label('1'), [])),
            ('cancel', self.client.post, ('cancel', self.label('1'), [])),
        ):
            method(reverse(f'contracts:{name}', args=[contract.pk]))
            self.assertEqual(self.log(), [expected])
        contract = self.create()
        self.log()
        self.client.post(reverse('contracts:delete', args=[contract.pk]))
        self.assertEqual(self.log(), [('delete', self.label('2'), [])])

    def test_contract_text(self):
        contract = self.create()
        self.log()
        page = self.client.get(reverse('contracts:context', args=[contract.pk]))
        sections = editor_text(page)
        sections[0]['clauses'][1]['text'] = 'Yangi matn'
        sections[0]['clauses'].insert(2, {'text': "Qo'shilgan", 'std': None})
        sections[1]['header'] = 'SARLAVHA'
        self.save_text(contract, page, sections)
        (event, label, changes), = self.log()
        self.assertEqual((event, label, [row[0] for row in changes]), ('edit', self.label('1'), ['point 2.2', 'point 2.3', 'point 3']))
        self.assertTrue(changes[0][1].startswith('Агар “СОТИБ ОЛУВЧИ” шартноманинг'))
        self.assertEqual([row[2] for row in changes], ['Yangi matn', "Qo'shilgan", 'SARLAVHA'])
        self.assertIsNone(changes[1][1])

        page = self.client.get(reverse('contracts:context', args=[contract.pk]))
        sections = editor_text(page)
        sections[0]['clauses'][1]['text'] = '<b>Yangi</b> matn'
        self.save_text(contract, page, sections)
        self.assertEqual(self.log(), [('edit', self.label('1'), [['text', None, None]])])

    def test_agreement(self):
        contract = self.create()
        self.log()
        self.client.post(reverse('contracts:add_additional', args=[contract.pk]), {'text_2_1': '<b>Yangi</b> band'})
        self.assertEqual(self.log(), [('create', self.label('1 / 1'), [['point 2.1', None, 'Yangi band']])])
        agreement = contract.agreement.get()
        self.client.get(reverse('contracts:public_agreement', args=[contract.pk, agreement.pk]))
        self.assertEqual(self.log(), [('edit', self.label('1 / 1'), [['is_public', False, True]])])

    def test_clients_and_products(self):
        save = lambda page, **data: self.client.post(reverse(page), data)
        save('users:save_client_person', client_name='Ali', pinfl='12345678901234', phone_number='+998901234567')
        self.assertEqual(self.log(), [('create', 'Ali', [
            ['client_name', None, 'Ali'], ['phone_number', None, '+998901234567'], ['pinfl', None, '12345678901234']])])
        person = Client_Person.objects.get()
        same = {'person_id': person.pk, 'client_name': 'Ali', 'address': '', 'email': ''}
        save('users:save_client_person', **same, phone_number='+998901234567')
        self.assertEqual(self.log(), [])
        save('users:save_client_person', **same, phone_number='+998900000000')
        self.assertEqual(self.log(), [('edit', 'Ali', [['phone_number', '+998901234567', '+998900000000']])])

        save('products:save', product_id=self.product.pk, name='Damas', category='1', measurement='1', cost='1 000')
        self.assertEqual(self.log(), [('edit', 'Damas', [['item_name', 'Damas <2024> & Labo', 'Damas']])])
        for event in ('archive', 'restore'):
            self.client.post(reverse('products:archive', args=[self.product.pk]))
            self.assertEqual(self.log(), [(event, 'Damas', [])])

    def test_new_organisation_is_one_entry(self):
        self.client.post(reverse('users:save_department'), {'department': 'Yangi', 'tin_number': '77', 'category': '2'})
        (event, label, changes), = self.log()
        self.assertEqual((event, label), ('create', 'Yangi'))
        self.assertEqual(sorted(row[0] for row in changes), ['category', 'department_name', 'tin_number'])

    def test_secrets_are_never_written(self):
        admin = User.objects.create_superuser('root', password='x')
        UserProfile.objects.create(user=admin, role='superadmin', department=self.department)
        self.client.force_login(admin)
        self.log()
        self.client.post(reverse('users:save_department'), {
            'department_id': self.department.pk, 'department': '"ROADSTAR" MCHJ', 'tin_number': '300000000', 'category': '1',
            'head_of_company': 'Direktor', 'email': 'dep@example.com', 'app_password': 'maxfiy'})
        self.assertEqual(self.log(), [('edit', '"ROADSTAR" MCHJ', [['app_password', None, None]])])
        self.client.post(reverse('users:save_password'), {
            'id': admin.pk, 'password': 'x', 'newpassword': 'maxfiy-7xp4', 'renewpassword': 'maxfiy-7xp4'})
        self.assertEqual(self.log(), [('edit', 'root', [['password', None, None]])])
        self.client.post(reverse('panel:create_user'), {'username': 'yangi', 'password': 'maxfiy-7xp4', 'role': 'moder', 'scope': 'all'})
        person = User.objects.get(username='yangi')
        self.assertNotIn('maxfiy', json.dumps(self.log()))
        self.client.post(reverse('panel:set_password', args=[person.pk]), {'password': 'maxfiy-9kt2'})
        self.assertEqual(self.log(), [('edit', 'yangi', [['password', None, None]])])
        account = DidoxSettings.objects.create(pk=1, partner_token='maxfiy', password='maxfiy', login='300000000', enabled=True)
        account.delete()
        self.assertNotIn('maxfiy', json.dumps(self.log()))

    def test_new_user_is_one_entry_with_role_and_organisation(self):
        self.client.force_login(User.objects.create_superuser('root', password='x'))
        self.log()
        self.client.post(reverse('panel:create_user'), {
            'username': 'yangi', 'password': 'kamt-7xp4', 'role': 'moder', 'scope': 'some', 'departments': [self.department.pk]})
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.event, entry.label, entry.department), ('create', 'yangi', self.department))
        self.assertEqual({row[0]: row[2] for row in entry.changes},
                         {'username': 'yangi', 'is_active': True, 'role': 'moder', 'department': '"ROADSTAR" MCHJ',
                          'departments': '"ROADSTAR" MCHJ'})

    def test_sign_in_is_logged_but_switching_the_organisation_is_not(self):
        self.client.logout()
        self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'xato'})
        self.assertEqual(self.log(), [])
        self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'pass'})
        self.assertEqual(self.log(), [('login', 'operator', [])])
        other = Department.objects.create(tin_number='5', category='1')
        self.log()
        self.client.post(reverse('users:choose_department'), {'department': other.pk})
        self.assertEqual(self.log(), [])

    def test_stronger_hash_at_sign_in_is_not_a_new_password(self):
        self.client.logout()
        self.log()
        with override_settings(PASSWORD_HASHERS=[
                'django.contrib.auth.hashers.ScryptPasswordHasher', 'django.contrib.auth.hashers.PBKDF2PasswordHasher']):
            before = User.objects.get(pk=self.user.pk).password
            self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'pass'})
        self.assertNotEqual(User.objects.get(pk=self.user.pk).password, before)
        self.assertEqual(self.log(), [('login', 'operator', [])])

    def test_message_sent_again(self):
        contract = self.create()
        contract.notifications.filter(channel='sms').update(status='failed')
        self.log()
        self.client.post(reverse('contracts:resend_notification', args=[contract.notifications.get(channel='sms').pk]))
        self.assertEqual(self.log(), [('resend', self.label('1'), [['sms', None, '+998901234567']])])

    def test_saved_clause(self):
        self.client.post(reverse('contracts:save_clause'), {'text': '<b>Tayyor</b> band'})
        self.client.post(reverse('contracts:delete_clause', args=[SavedClause.objects.get().pk]))
        self.assertEqual(self.log(), [('create', 'Tayyor band', [['text', None, 'Tayyor band']]),
                                      ('delete', 'Tayyor band', [['text', 'Tayyor band', None]])])

    def test_log_outlives_the_people_and_things_in_it(self):
        contract = self.create()
        contract.delete()
        event, label, changes = self.log(ContractNew)[-1]
        self.assertEqual((event, label), ('delete', self.label('1')))
        self.assertIn(['summ', 4500000, None], changes)

        Client_company.objects.create(client_name='Alfa')
        ActivityLog.objects.update(author=self.user, author_name='Ali Valiyev', department=self.department)
        self.user.delete()
        self.department.delete()
        entry = ActivityLog.objects.get(label='Alfa')
        self.assertEqual((entry.author, entry.author_name, entry.department), (None, 'Ali Valiyev', None))

    def test_deleting_an_organisation_with_its_people(self):
        Department.objects.get(pk=self.department.pk).delete()  # takes the profiles with it
        self.assertEqual({(event, label) for event, label, _changes in self.log()},
                         {('edit', 'operator'), ('delete', '"ROADSTAR" MCHJ')})

    def test_command_on_the_server_has_no_author(self):
        Client_company.objects.create(client_name='Shina')
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.author, entry.author_name, entry.label), (None, '', 'Shina'))

    def test_broken_log_does_not_stop_the_work(self):
        with patch.object(ActivityLog, 'save', side_effect=DatabaseError), self.assertLogs('contracts.activity', 'ERROR'):
            contract = self.create()
        self.assertEqual(contract.contract_items.count(), 2)

    def test_refused_form_leaves_nothing_in_the_log(self):
        self.create()
        self.log()
        self.client.post(reverse('contracts:create_contract_company'), self.form(**{'amount[]': ['1', '9' * 12]}))
        self.assertEqual(self.log(ContractNew), [])


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class ActivityPageTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.create()
        self.url = reverse('users:activity')
        self.name = '№ 1, "A&B" <MCHJ>'

    def page(self, **data):
        return self.client.get(self.url, data)

    def test_only_a_superadmin_sees_the_log(self):
        for role in ('moder', 'regionaladmin'):
            UserProfile.objects.update(role=role)
            self.assertEqual(self.page().status_code, 403)
            for name, args in (('users:index', []), ('contracts:detail', [self.contract.pk])):
                page = self.client.get(reverse(name, args=args))
                self.assertNotContains(page, self.url)
                self.assertNotContains(page, 'timeline')
        UserProfile.objects.update(role='superadmin')
        self.assertContains(self.page(), '№ 1, ')
        self.assertContains(self.client.get(reverse('users:index')), 'timeline')
        self.assertContains(self.detail(self.contract), f'{self.url}?kind=contract&amp;object={self.contract.pk}')
        self.client.logout()
        self.assertEqual(self.page().status_code, 302)

    def test_filters(self):
        UserProfile.objects.update(role='superadmin')
        other = User.objects.create_user('boshqa')
        labels = lambda **data: [log.label for log in self.page(**data).context['page']]
        self.assertEqual(labels(kind='contract'), [self.name])
        self.assertEqual(labels(kind='contract', object=self.contract.pk), [self.name])
        self.assertEqual(labels(kind='contract', object=self.contract.pk + 1), [])
        self.assertEqual(labels(kind='contract', user=self.user.pk), [self.name])
        self.assertEqual(labels(user=other.pk), [])
        self.assertEqual(labels(event='create', q='a&b'), [self.name, '"A&B" <MCHJ>'])
        self.assertEqual(labels(kind='contract', department=self.department.pk), [self.name])
        self.assertEqual(labels(to='2020-01-01'), [])
        everything = len(labels())
        self.assertEqual(len(labels(kind='x', event='x', user='x', department='²', object='x')), everything)

    def test_page_shows_the_changes(self):
        UserProfile.objects.update(role='superadmin')
        self.client.post(reverse('users:save_client_company'), {
            'client_id': self.contract.client_company_id, 'tin_number': '123456789', 'client_name': '<b>Yangi</b>'})
        page = self.page(kind='company', event='edit')
        self.assertContains(page, '<del>&quot;A&amp;B&quot; &lt;MCHJ&gt;</del>')
        self.assertContains(page, '<ins>&lt;b&gt;Yangi&lt;/b&gt;</ins>')
        self.assertContains(page, reverse('users:edit_client_company', args=[self.contract.client_company_id]))

    def test_picture_of_a_product_is_shown_by_its_name(self):
        UserProfile.objects.update(role='superadmin')
        self.client.post(reverse('products:save'), {
            'product_id': self.product.pk, 'name': 'Damas', 'category': '1', 'measurement': '1', 'cost': '1 000', 'picture': 'bus'})
        self.assertIn(['picture', None, 'bus'], ActivityLog.objects.get(content_type__model='mahsulot', event='edit').changes)
        self.assertContains(self.page(kind='product', event='edit'), '<ins>Avtobus</ins>')

    def test_entries_without_details_or_with_things_that_are_gone(self):
        UserProfile.objects.update(role='superadmin')
        contracts = ContentType.objects.get_for_model(ContractNew)
        ActivityLog.objects.create(content_type=contracts, object_id=999, event='edit')
        gone = ContentType.objects.create(app_label='x', model='gone')
        ActivityLog.objects.create(content_type=gone, object_id=1, event='edit', changes=[['nima', 1, 2]])
        self.contract.deleted = True
        self.contract.save()
        page = self.page()
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, reverse('contracts:detail', args=[self.contract.pk]))

    def test_queries_do_not_grow_with_the_list(self):
        UserProfile.objects.update(role='superadmin')
        Mahsulot.objects.create(pk=9, item_name='9')
        Client_Person.objects.create(client_name='9', pinfl='9')
        self.page()  # the content types are cached from now on
        with CaptureQueriesContext(connection) as before:
            self.page()
        for number in range(20):
            Client_company.objects.create(client_name=str(number))
            Client_Person.objects.create(client_name=str(number), pinfl=f'1{number}')
            Mahsulot.objects.create(pk=10 + number, item_name=str(number))
        with CaptureQueriesContext(connection) as after:
            self.page()
        self.assertLessEqual(len(after), len(before))
        self.assertLess(len(after), 16)

    def test_every_tracked_field_exists(self):
        for model, names in activity.TRACKED.items():
            for name in names:
                model._meta.get_field(name)
