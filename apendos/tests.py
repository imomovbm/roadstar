"""Django's own admin panel at /apendos/: who gets in, what is shown, what can be changed, what is found."""
import logging
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import DatabaseError, connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from contracts.models import (
    ActivityLog, Agreement, ContractNew, ContractTemplate, DidoxDocument, Notification, SavedClause,
)
from contracts.tests import Fixtures
from products.models import Mahsulot
from users.models import Client_company, Client_Person, Department, DidoxAccount, DidoxSettings, UserProfile
from . import findings
from .base import address_of, list_address
from .models import FailedSignIn, SiteError
from .site import site

START = '/apendos/'


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p', SOLIQ_API_KEY='k', EMAIL_HOST_PASSWORD='p')
class PanelCase(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.create()
        self.client_company = self.contract.client_company
        self.root = User.objects.create_superuser('root', password='pass')
        self.client.force_login(self.root)

    def get(self, address, status=200, **data):
        response = self.client.get(address, data)
        self.assertEqual(response.status_code, status, address)
        return response

    def one_of_each(self):
        """A record for every list."""
        person = Client_Person.objects.create(client_name='Ali', pinfl='1' * 14)
        kind = ContentType.objects.get_for_model(ContractNew)
        return [
            self.contract, self.client_company, person, self.product, self.department, self.user,
            Agreement.objects.create(contract=self.contract, code=1, summ=5),
            self.contract.notifications.first(),
            DidoxDocument.objects.create(contract=self.contract, status='draft', doc_id='d'),
            ContractTemplate.objects.create(department=self.department, sections=[
                {'header': 'I', 'std': 1, 'clauses': [{'text': 'matn', 'std': '1.1'}]}]),
            SavedClause.objects.create(text='Band', author=self.user),
            DidoxAccount.objects.create(department=self.department, login='didox', password='maxfiy-didox', user_token='maxfiy-token'),
            DidoxSettings.objects.create(pk=DidoxSettings.PK, enabled=True, partner_token='maxfiy-hamkor', eimzo_key='maxfiy-eimzo'),
            ActivityLog.objects.filter(content_type=kind).latest('pk'),
            SiteError.objects.create(key='k', title='ValueError: x', place='a.py:1', details='Traceback'),
            FailedSignIn.objects.create(login='operator', person=self.user, ip='10.0.0.1'),
        ]


class AccessTests(PanelCase):
    def addresses(self):
        yield from (START, f'{START}feed/', f'{START}search/?q=a', f'{START}autocomplete/', f'{START}jsi18n/', f'{START}no/such/')
        for record in (self.contract, self.root):
            yield from (address_of(record), list_address(record._meta.model), address_of(record).replace('change', 'delete'))

    @override_settings(DEBUG=False)
    def test_for_everybody_else_there_is_no_such_page(self):
        boss = User.objects.create_user('boss')
        UserProfile.objects.create(user=boss, role='superadmin')
        nobody = User.objects.create_user('nobody', is_staff=True)
        for user in (self.user, boss, nobody):
            self.client.force_login(user)
            unknown = self.get('/no-such-page/', 404).content
            for address in self.addresses():
                for send in (self.client.get, self.client.post):
                    response = send(address)
                    self.assertEqual(response.status_code, 404, address)
                    clean = lambda page: re.sub(rb'csrf\w*"[^>]*|nonce="[^"]*"', b'', page)
                    self.assertEqual(clean(response.content), clean(unknown), address)
        self.assertTrue(ContractNew.objects.filter(pk=self.contract.pk).exists())

    def test_signed_out_goes_to_the_usual_sign_in_page_and_back(self):
        self.client.logout()
        for address in self.addresses():
            self.assertIn(reverse('users:login'), self.client.get(address).url)
        page = reverse('users:login')
        response = self.client.post(f'{page}?next={START}', {'username': 'root', 'password': 'pass', 'next': START})
        self.assertRedirects(response, START)

    def test_blocked_superuser_stays_out(self):
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.get(START, 302)

    def test_nothing_on_the_site_leads_here(self):
        for name in ('users:index', 'users:user_profile', 'panel:users', 'contracts:index', 'users:activity'):
            self.assertNotContains(self.client.get(reverse(name), follow=True), 'apendos')
        self.assertNotIn(b'apendos', self.client.get('/robots.txt').content)

    def test_django_s_own_sign_in_and_password_pages_are_not_there(self):
        for page in ('login/', 'logout/', 'password_change/', 'contracts/', 'r/1/1/'):
            self.get(START + page, 404)


class PagesTests(PanelCase):
    def test_every_list_has_all_its_pages(self):
        records = self.one_of_each()
        self.assertEqual({type(record) for record in records}, set(site._registry))
        self.assertEqual({model for _title, models in site.menu for model, *_look in models}, set(site._registry))
        for record in records:
            with self.subTest(type(record).__name__):
                page = self.get(list_address(type(record)))
                self.assertContains(page, address_of(record))
                changelist = page.context['cl']
                for spec in changelist.filter_specs:
                    for choice in spec.choices(changelist):
                        if choice.get('query_string', '?') != '?':
                            self.get(list_address(type(record)) + choice['query_string'])
                for number, _column in enumerate(changelist.list_display):
                    self.get(list_address(type(record)), o=number)
                if changelist.search_fields:
                    self.get(list_address(type(record)), q="a'")
                self.get(address_of(record))
                self.assertNotContains(self.get(address_of(record), _look=1), '<html')
                self.assertRedirects(self.client.get(address_of(record).replace('change', 'history')),
                                     site.get_model_admin(type(record)).log_address(record))

    def test_passwords_and_tokens_are_never_shown(self):
        records = self.one_of_each()
        Department.objects.update(app_password='maxfiy-gmail')
        secrets = ['maxfiy', self.user.password, self.root.password, self.contract.public_token]
        for record in records:
            for page in (self.get(list_address(type(record))), self.get(address_of(record)), self.get(address_of(record), _look=1)):
                text = page.content.decode()
                for secret in secrets:
                    if not (secret == self.contract.public_token and isinstance(record, Notification)):  # the text that the client got
                        self.assertNotIn(secret, text, record)

    def test_queries_do_not_grow_with_the_list(self):
        def count(model):
            with CaptureQueriesContext(connection, ) as queries:
                self.get(list_address(model))
            return len(queries)
        models = (ContractNew, Client_company, Notification, ActivityLog)
        for model in models:
            self.get(list_address(model))
        before = [count(model) for model in models]
        self.client.force_login(self.user)
        for number in range(4):
            self.create(tin_number=f'50000000{number}')
        self.client.force_login(self.root)
        self.assertEqual([count(model) for model in models], before)

    def test_which_address_sends_the_emails_of_an_organisation(self):
        page = lambda: self.get(address_of(self.department))
        self.assertContains(page(), 'dep@example.com')
        Department.objects.update(app_password='')
        self.assertContains(page(), 'Sayt pochtasi')
        with override_settings(EMAIL_HOST_PASSWORD=''):
            self.assertContains(page(), 'Sozlanmagan')
            self.assertContains(self.get(START), 'SITE_EMAIL_PASSWORD')

    def test_history_of_one_record_has_its_name(self):
        page = self.get(site.get_model_admin(ContractNew).log_address(self.contract))
        self.assertContains(page, f'Shartnoma: № {self.contract.code}')
        self.get(list_address(ActivityLog), content_type__id__exact='x', object_id='1', status=302)

    def test_search_looks_in_every_list(self):
        self.one_of_each()
        found = self.get(f'{START}search/', q='operator').json()['results']
        self.assertIn(address_of(self.user), [row['url'] for row in found])
        self.assertGreater(len({row['group'] for row in found}), 1)
        self.assertEqual(self.get(f'{START}search/', q=' ').json(), {'results': []})

    def test_live_list_sends_only_what_is_new(self):
        newest = ActivityLog.objects.latest('pk').pk
        self.get(f'{START}feed/', 204, after=newest)
        self.client_company.phone_number = '+998900000000'
        self.client_company.save()
        self.assertContains(self.get(f'{START}feed/', after=newest), f'data-id="{ActivityLog.objects.latest("pk").pk}"')

    def test_start_page_without_any_data(self):
        for model in (ActivityLog, ContractNew):
            model.objects.all().delete()
        self.get(START)
        self.get(START, person='x')


class ChangeTests(PanelCase):
    def form_of(self, record, **changes):
        form = self.get(address_of(record)).context['form']
        data = {name: '' if (value := form[name].value()) is None else value for name in form.fields}
        return {name: value for name, value in {**data, **changes}.items() if value is not False}

    def save(self, record, **changes):
        response = self.client.post(address_of(record), self.form_of(record, **changes))
        record.refresh_from_db()
        return response

    def act(self, model, action, *records, **more):
        return self.client.post(list_address(model), {'action': action, 'index': 0, '_selected_action': [row.pk for row in records], **more}, follow=True)

    def test_change_is_saved_and_logged(self):
        text = self.contract.sections
        self.assertRedirects(self.save(self.contract, code='77', manager='Yangi'), list_address(ContractNew))
        self.assertEqual((self.contract.code, self.contract.manager, self.contract.sections), ('77', 'Yangi', text))
        entry = ActivityLog.objects.latest('pk')
        self.assertEqual((entry.author, entry.event), (self.root, 'edit'))
        self.assertIn(['manager', 'Menejer', 'Yangi'], entry.changes)
        from django.contrib.admin.models import LogEntry
        self.assertFalse(LogEntry.objects.exists())

    def test_number_that_is_in_use_is_refused(self):
        other = ContractNew.objects.create(partner=self.department, code='9')
        self.assertContains(self.save(self.contract, code='9'), 'bunday raqamli shartnoma bor')
        self.assertEqual(self.contract.code, '1')
        ContractNew.objects.filter(pk=other.pk).update(created_date=timezone.localdate() - timedelta(days=366))
        self.assertEqual(self.save(self.contract, code='9').status_code, 302)

    def test_contract_has_one_client(self):
        person = Client_Person.objects.create(client_name='Ali')
        self.assertContains(self.save(self.contract, client_person=person.pk), 'Mijoz bitta')
        self.assertEqual(self.save(self.contract, client_person=person.pk, client_company='').status_code, 302)
        self.assertEqual(self.contract.get_client(), person)

    def test_contract_that_the_client_got_in_didox_is_locked(self):
        DidoxSettings.objects.create(
            pk=DidoxSettings.PK, enabled=True, partner_token='t', login=self.department.tin_number, password='p')
        DidoxDocument.objects.create(contract=self.contract, status='signed', doc_id='d', sent_at=timezone.now())
        page = self.get(address_of(self.contract))
        self.assertContains(page, 'Didox orqali mijozga yuborilgan')
        self.assertFalse(page.context['form'].fields)
        self.assertEqual(self.client.post(address_of(self.contract), {'code': '5'}).status_code, 403)
        DidoxSettings.objects.update(enabled=False)
        ContractNew.objects.update(deleted=True)
        self.assertEqual(self.client.post(address_of(self.contract).replace('change', 'delete'), {'post': 'yes'}).status_code, 403)

    def test_deleted_contract_comes_back(self):
        ContractNew.objects.update(deleted=True)
        self.assertContains(self.act(ContractNew, 'restore', self.contract), 'Qaytarilgan shartnomalar: 1')
        self.contract.refresh_from_db()
        self.assertFalse(self.contract.deleted)
        self.assertEqual(ActivityLog.objects.latest('pk').event, 'restore')
        # but not when its number has been given to another one
        ContractNew.objects.update(deleted=True)
        ContractNew.objects.create(partner=self.department, code=self.contract.code)
        self.assertContains(self.act(ContractNew, 'restore', self.contract), 'Qaytarilgan shartnomalar: 0')
        self.assertContains(self.save(self.contract, deleted=False), 'bunday raqamli shartnoma bor')
        self.assertTrue(self.contract.deleted)

    def test_only_what_nothing_depends_on_can_be_deleted_for_good(self):
        def delete(record):
            status = self.client.post(address_of(record).replace('change', 'delete'), {'post': 'yes'}).status_code
            self.assertEqual(type(record).objects.filter(pk=record.pk).exists(), status == 403, record)
            return status == 302
        records = {type(record): record for record in self.one_of_each()}
        gone = {model for model, record in records.items() if model is not DidoxDocument and delete(record)}
        self.assertEqual(gone, {Client_Person, SavedClause, SiteError, FailedSignIn})
        records[DidoxDocument].delete()
        self.assertFalse(delete(Mahsulot.objects.get(pk=1)))
        self.assertTrue(delete(Mahsulot.objects.create(pk=50, item_name='Ortiqcha', category='1')))
        ContractNew.objects.update(deleted=True)
        self.assertTrue(delete(self.contract))
        self.assertEqual(ActivityLog.objects.latest('pk').event, 'delete')
        self.assertTrue(delete(self.client_company))

    def test_deleting_many_skips_nothing_silently(self):
        """One contract that must stay: Django refuses all of them and says so."""
        gone = ContractNew.objects.create(partner=self.department, code='9', deleted=True)
        self.act(ContractNew, 'delete_selected', gone, self.contract, post='yes')
        self.assertEqual(ContractNew.objects.count(), 2)
        self.act(ContractNew, 'delete_selected', gone, post='yes')
        self.assertEqual(ContractNew.objects.get(), self.contract)

    def test_nobody_locks_themselves_out(self):
        self.assertFalse(self.get(address_of(self.root)).context['form'].fields)
        self.assertEqual(self.client.post(address_of(self.root), {}).status_code, 403)
        self.save(self.user, is_active=False)
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.user.username, 'operator')

    def test_new_records_only_where_it_makes_sense(self):
        for model in site._registry:
            self.get(reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_add'),
                     200 if model in (Client_company, Client_Person, Mahsulot) else 403)
        self.client.post(reverse('admin:users_client_person_add'), {'client_name': 'Vali', 'pinfl': '2' * 14})
        self.assertEqual(Client_Person.objects.get().client_name, 'Vali')

    def test_old_values_that_are_no_longer_a_choice_stay(self):
        Mahsulot.objects.filter(pk=self.product.pk).update(measurement='qadimgi')
        self.save(self.product, item_name='Labo')
        self.assertEqual((self.product.item_name, self.product.measurement), ('Labo', 'qadimgi'))

    def test_errors_are_solved_and_opened_again(self):
        error = SiteError.objects.create(key='k', title='x')
        self.assertContains(self.get(START), 'class="side-count"')
        self.act(SiteError, 'solve', error)
        self.assertNotContains(self.get(START), 'class="side-count"')
        self.act(SiteError, 'reopen', error)
        error.refresh_from_db()
        self.assertIsNone(error.solved_at)

    def test_message_is_marked_as_read(self):
        Notification.objects.update(status='failed')
        message = Notification.objects.first()
        self.act(Notification, 'mark_read', message)
        message.refresh_from_db()
        self.assertEqual(message.read_by, self.root)


class RecordingTests(PanelCase):
    def setUp(self):
        super().setUp()
        logging.getLogger('django.request').setLevel(logging.CRITICAL + 1)  # quiet, but not for the panel: see fail()
        self.addCleanup(logging.getLogger('django.request').setLevel, logging.NOTSET)
        self.client.raise_request_exception = False

    def fail(self, text='birinchi', address=None):
        logging.getLogger('django.request').setLevel(logging.ERROR)
        with patch('contracts.views.get_object_or_404', side_effect=ValueError(text)), patch('logging.StreamHandler.emit'):
            response = self.client.get(address or reverse('contracts:detail', args=[self.contract.pk]), {'token': 'maxfiy'})
        self.assertEqual(response.status_code, 500)

    def test_error_page_is_written_down_once(self):
        self.fail()
        error = SiteError.objects.get()
        self.assertEqual((error.title, error.person, error.count), ('ValueError: birinchi', self.root, 1))
        self.assertTrue(error.place.startswith('contracts/'), error.place)
        self.assertEqual(error.address, f'GET {reverse("contracts:detail", args=[self.contract.pk])}')
        self.assertIn('Traceback', error.details)
        self.assertNotIn('maxfiy', f'{error.address}{error.details}')
        # The same again, after it was called solved: open again, and counted.
        SiteError.objects.update(solved_at=timezone.now())
        self.fail('ikkinchi')
        error = SiteError.objects.get()
        self.assertEqual((error.title, error.count, error.solved_at), ('ValueError: ikkinchi', 2, None))

    def test_messages_of_the_code_are_written_down_too(self):
        with patch('logging.StreamHandler.emit'):
            logging.getLogger('contracts.notifications').error("Could not send %s", 5)
            logging.getLogger('contracts.notifications').error("Could not send %s", 6)
            logging.getLogger('contracts.notifications').warning("Not an error")
            logging.getLogger('django.security.DisallowedHost').error("A robot")
        error = SiteError.objects.get()
        self.assertEqual((error.title, error.count), ('Could not send 6', 2))

    def test_recording_never_breaks_the_page(self):
        with patch('apendos.models.SiteError.objects.filter', side_effect=DatabaseError):
            self.fail()
        self.assertFalse(SiteError.objects.exists())

    def test_old_errors_go_away(self):
        SiteError.objects.create(key='old', title='x', last_at=timezone.now() - timedelta(days=200))
        self.fail()
        self.assertEqual(SiteError.objects.get().title, 'ValueError: birinchi')

    def sign_in(self, login, password='xato'):
        self.client.logout()
        self.client.post(reverse('users:login'), {'username': login, 'password': password}, headers={'user-agent': 'Brauzer'})

    def test_refused_sign_ins(self):
        for login in ('operator', 'OPERATOR'):
            self.sign_in(login)
        known = FailedSignIn.objects.get()
        self.assertEqual((known.login, known.person, known.count, known.browser), ('operator', self.user, 2, 'Brauzer'))
        self.sign_in('Maxfiy-parol-1')  # a password typed into the wrong field
        self.assertEqual(FailedSignIn.objects.latest('pk').login, 'Ma…')
        FailedSignIn.objects.update(last_at=timezone.now() - timedelta(hours=2))
        self.sign_in('operator')
        self.assertEqual(FailedSignIn.objects.filter(person=self.user).count(), 2)
        self.sign_in('operator', 'pass')
        self.assertEqual(FailedSignIn.objects.count(), 3)

    def test_sign_in_page_works_when_nothing_can_be_written(self):
        with patch('apendos.models.FailedSignIn.objects.filter', side_effect=DatabaseError), self.assertLogs('apendos.recording', 'ERROR'):
            self.sign_in('operator')


class FindingsTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.contract.contract_items.update(cost=1_000_000)
        ContractNew.objects.update(summ=3_000_000)
        ActivityLog.objects.all().delete()  # new accounts, maybe made at night
        self.quiet = self.keys()

    def keys(self):
        found, fine = findings.look()
        self.assertEqual(len(found) + len(fine), 16)
        for row in found:
            for address in [row['address'], *(one['address'] for one in row['rows'])]:
                if address:
                    self.assertEqual(self.client.get(address).status_code, 200, address)
        self.found = {row['key']: row for row in found}
        return set(self.found)

    def new(self):
        return self.keys() - self.quiet

    def log(self, **fields):
        kind = ContentType.objects.get_for_model(fields.pop('model', ContractNew))
        entry = ActivityLog.objects.create(**{
            'author': self.user, 'event': 'edit', 'content_type': kind, 'object_id': 1, 'label': '№ 1', 'changes': [], **fields})
        noon = timezone.now().replace(hour=7)  # in Tashkent
        ActivityLog.objects.filter(pk=entry.pk).update(created_at=fields.get('created_at', noon))
        return entry

    def test_a_healthy_site_has_no_findings(self):
        self.assertEqual(self.quiet, {'server_settings'})  # this copy sends no messages by itself
        self.assertContains(self.get(START), 'NOTIFICATIONS_BACKGROUND=False')

    def test_errors_and_messages(self):
        SiteError.objects.create(key='k', title='x')
        self.assertEqual(self.new(), {'errors'})
        email, sms = self.contract.notifications.order_by('pk')
        Notification.objects.filter(pk=email.pk).update(status='failed', last_error='x')
        Notification.objects.filter(pk=sms.pk).update(next_attempt_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.new(), {'errors', 'failed_messages', 'stuck_messages'})

    def test_contracts_with_something_wrong(self):
        ContractNew.objects.create(partner=self.department, code=self.contract.code)
        self.assertEqual(self.new(), {'same_numbers', 'nobody', 'no_goods'})
        self.assertEqual(self.found['same_numbers']['count'], 1)
        ContractNew.objects.exclude(pk=self.contract.pk).update(code='2', deleted=True)
        ContractNew.objects.update(summ=3_500_000)
        self.assertEqual(self.new(), {'wrong_sums'})
        # The first product is left out of documents and may be left out of the sum.
        self.contract.contract_items.create(item_id=1, amount=1, cost=500_000)
        self.assertEqual(self.new(), set())
        ContractNew.objects.update(summ=3_000_000)
        self.assertEqual(self.new(), set())

    def test_agreement_with_another_sum(self):
        agreement = Agreement.objects.create(contract=self.contract, code=1, summ=7)
        agreement.items.create(item=self.product, amount=1, cost=8)
        self.assertEqual(self.new(), {'wrong_sums'})

    def test_didox(self):
        DidoxDocument.objects.create(contract=self.contract, last_error='x')
        DidoxAccount.objects.create(department=self.department, enabled=True, last_error='x')
        self.assertEqual(self.new(), {'didox_errors'})
        self.assertEqual(self.found['didox_errors']['count'], 2)

    def test_password_guesses(self):
        FailedSignIn.objects.create(login='operator', person=self.user, count=3)
        self.assertEqual(self.new(), set())
        FailedSignIn.objects.create(login='operator', person=self.user, count=2, ip='10.0.0.2')
        self.assertEqual(self.new(), {'password_guesses'})

    def test_rights(self):
        self.log(model=User, changes=[['first_name', 'a', 'b']])
        self.log(model=User, event='login')
        self.assertEqual(self.new(), set())
        self.log(model=User, changes=[['password', None, None]])
        self.log(model=User, event='create')
        self.assertEqual(self.new(), {'rights_changed'})
        self.assertEqual(self.found['rights_changed']['count'], 2)

    def test_much_lower_sums_and_deleted_contracts(self):
        self.log(changes=[['summ', 100, 81]])
        self.log(changes=[['summ', None, 5]])
        self.assertEqual(self.new(), set())
        self.log(changes=[['summ', 100, 80]])
        self.log(event='delete')
        self.assertEqual(self.new(), {'lowered_sums', 'deleted_contracts'})
        self.assertIn('100 → 80', self.found['lowered_sums']['rows'][0]['note'])

    def test_canceled_after_closing(self):
        ContractNew.objects.update(canceled=True)
        self.assertEqual(self.new(), set())
        ContractNew.objects.update(done_deal=True)
        self.assertEqual(self.new(), {'canceled_after_closing'})

    def test_night_work(self):
        yesterday = timezone.now() - timedelta(days=1)
        at = lambda hour, minute: yesterday.replace(hour=hour, minute=minute, second=0, microsecond=0)
        for hour, minute, night in ((16, 59, False), (17, 0, True), (0, 59, True), (1, 0, False)):  # UTC: 5 hours less
            entry = self.log(created_at=at(hour, minute))
            self.assertEqual(self.new(), {'night_work'} if night else set(), (hour, minute))
            entry.delete()

    def test_a_broken_check_is_a_finding_and_not_an_error_page(self):
        broken = next(one for one in findings._checks if one.key == 'nobody')
        with patch.object(broken, 'find', side_effect=ValueError), patch('logging.StreamHandler.emit'):
            self.assertEqual(len(findings.look()[1]), 14)
        self.assertEqual(self.new(), {'errors'})
        self.assertIn('The check nobody failed', SiteError.objects.get().details)

    def test_forgotten_accounts(self):
        long_ago = timezone.now() - timedelta(days=100)
        User.objects.filter(pk=self.user.pk).update(date_joined=long_ago, last_login=None)
        self.assertEqual(self.new(), {'forgotten_accounts'})
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.new(), set())
