import itertools
import json
import runpy
import smtplib
import ssl
import threading
import time
from datetime import date, datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr
from io import BytesIO
from unittest.mock import patch

import httpx
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.http import QueryDict
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from eskiz_sms import request as eskiz_request
from eskiz_sms.exceptions import BadRequest, HTTPError, InvalidCredentials
from docx import Document
from openpyxl import load_workbook

from contracts import notifications
from contracts.clauses import clean_clause, simplify_html
from contracts.models import ActivityLog, Agreement, ContractContext, ContractNew, Notification, SavedClause
from contracts.sections import contract_sections, plain_sections, standard_sections, version
from contracts.services import create_contract, parse_decimal
from contracts.utils import num_to_uz_cyrillic_text
from products.models import Mahsulot
from users.models import Client_company, Client_Person, Department, UserProfile


def editor_text(page):
    """What the points editor sends back when nothing is changed."""
    return [{
        'header': section['header'], 'std': section['std'],
        'clauses': [{'text': simplify_html(clause['text']), 'std': clause['std']} for clause in section['clauses']],
    } for section in page.context['sections']]


class Fixtures:
    def setUp(self):
        self.department = Department.objects.create(
            department_name='"ROADSTAR" MCHJ', tin_number='300000000', category='1',
            email='dep@example.com', app_password='secret', head_of_company='Direktor',
        )
        self.user = User.objects.create_user('operator', password='pass')
        UserProfile.objects.create(user=self.user, role='moder', department=self.department)
        Mahsulot.objects.create(pk=1, item_name='Xizmat', category='1')
        self.product = Mahsulot.objects.create(
            pk=2, item_name='Damas <2024> & Labo', category='1', measurement='1', default_cost=1000,
        )
        self.client.force_login(self.user)

    def form(self, **changes):
        data = {
            'client_id': '', 'tin_number': '123456789', 'client_name': '"A&B" <MCHJ>',
            'address': 'Buxoro', 'account_number': '2020', 'bank_address': 'Bank', 'mfo': '00123',
            'phone_number': '+998901234567', 'email': 'client@example.com',
            'head_of_company': 'Rahbar', 'manager': 'Menejer', 'is_public': 'true',
            'product[]': ['2', '2'], 'cost[]': ['1000000', '2 500 000'], 'amount[]': ['2', '1'],
        }
        data.update(changes)
        return data

    def post(self, **changes):
        """The same form as the view reads it."""
        post = QueryDict(mutable=True)
        for key, value in self.form(**changes).items():
            post.setlist(key, value if isinstance(value, list) else [value])
        return post

    def create(self, kind='company', **changes):
        response = self.client.post(reverse(f'contracts:create_contract_{kind}'), self.form(**changes))
        self.assertEqual(response.status_code, 302)
        return ContractNew.objects.order_by('-pk').first()

    def save_text(self, contract, page, sections, name='context'):
        return self.client.post(reverse(f'contracts:{name}', args=[contract.pk]), {
            'version': page.context['version'], 'sections': json.dumps(sections)})

    def detail(self, contract):
        return self.client.get(reverse('contracts:detail', args=[contract.pk]))


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p')
class ContractCreationTests(Fixtures, TestCase):
    def test_creation_saves_everything_without_touching_the_network(self):
        with patch('contracts.notifications._send_email') as email, \
             patch('contracts.notifications.EskizSMS') as eskiz:
            contract = self.create()
        email.assert_not_called()
        eskiz.assert_not_called()
        self.assertEqual((contract.code, contract.summ), ('1', 4500000))
        self.assertEqual(contract.contract_items.count(), 2)
        self.assertTrue(contract.public_token)
        self.assertEqual(
            list(contract.notifications.order_by('pk').values_list('channel', 'recipient', 'status')),
            [('email', 'client@example.com', 'pending'), ('sms', '+998901234567', 'pending')],
        )
        sms = contract.notifications.get(channel='sms').body
        self.assertIn("summasi 4,500,000 so'm 1-raqamli shartnoma imzolash uchun Didox orqali yuborildi.", sms)
        self.assertIn(f'/contracts/public-pdf/{contract.public_token}/', sms)

    def test_contract_survives_a_broken_queue(self):
        with patch.object(Notification.objects, 'bulk_create', side_effect=DatabaseError), \
             self.assertLogs('contracts.notifications', 'ERROR'):
            contract = self.create()
        self.assertEqual(contract.contract_items.count(), 2)

    def test_numbers_continue_even_after_a_non_numeric_code(self):
        ContractNew.objects.create(partner=self.department, code='41/AB')
        self.assertEqual(self.create().code, '42')

    def test_yatt_keeps_pinfl_and_passport(self):
        page = self.client.get(reverse('contracts:create_contract_yatt'))
        self.assertContains(page, f'action="{reverse("contracts:create_contract_yatt")}"')
        # This client was saved earlier through the company page, without PINFL.
        old = Client_company.objects.create(tin_number='123456789')
        contract = self.create('yatt', pinfl_number='12345678901234', passport_series='AB1234567')
        self.assertEqual(contract.client_company, old)
        old.refresh_from_db()
        self.assertEqual(old.pinfl_number_if_yatt, '12345678901234')
        self.assertEqual(old.passport_series_number_if_yatt, 'AB1234567')

    def test_two_yatt_without_inn(self):
        for pinfl in ('12345678901234', '22345678901234'):
            self.create('yatt', pinfl_number=pinfl, tin_number='')
        self.assertEqual(Client_company.objects.filter(tin_number=None).count(), 2)

    def test_stale_client_id_does_not_overwrite_another_client(self):
        other = Client_company.objects.create(tin_number='999999999', client_name='Boshqa')
        contract = self.create(client_id=other.pk)
        other.refresh_from_db()
        self.assertEqual(other.client_name, 'Boshqa')
        self.assertNotEqual(contract.client_company, other)

    def test_person_contract(self):
        contract = self.create('person', pinfl_number='12345678901234', passport_number='AA1234567')
        self.assertEqual(contract.client_person.pinfl, '12345678901234')
        self.assertEqual(self.create('person', pinfl_number='12345678901234').client_person, contract.client_person)

    def test_invalid_data_shows_a_message_and_saves_nothing(self):
        Client_company.objects.create(tin_number='123456789')
        first = Client_company.objects.create(pinfl_number_if_yatt='12345678901234', tin_number='5')
        response = self.client.post(
            reverse('contracts:create_contract_yatt'),
            self.form(pinfl_number='12345678901234', client_id=first.pk), follow=True,
        )
        self.assertContains(response, 'alert-danger')
        self.assertFalse(ContractNew.objects.exists())

    def test_edit_replaces_items(self):
        contract = self.create()
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]), self.form(
            client_id='', **{'product[]': ['2'], 'cost[]': ['10'], 'amount[]': ['3']}))
        contract.refresh_from_db()
        self.assertEqual((contract.summ, contract.contract_items.count()), (30, 1))
        self.assertIsNotNone(contract.client_company)

    def test_user_without_department_is_sent_to_choose_one(self):
        UserProfile.objects.update(department=None)
        for name in ('contracts:index', 'contracts:create_contract_company', 'products:index'):
            self.assertRedirects(self.client.get(reverse(name)), reverse('users:choose_department'))


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p', EMAIL_HOST_PASSWORD='')
class DeliveryTests(Fixtures, TestCase):
    def test_command_sends_email_with_pdf_and_sms(self):
        contract = self.create()
        with patch('contracts.notifications.EskizSMS') as eskiz:
            call_command('send_notifications', verbosity=0)
            call_command('send_notifications', verbosity=0)  # nothing is sent twice
        eskiz.return_value.send_sms.assert_called_once()
        self.assertEqual(len(mail.outbox), 1)
        name, content, mimetype = mail.outbox[0].attachments[0]
        self.assertTrue(content.startswith(b'%PDF'))
        self.assertEqual(mail.outbox[0].from_email, 'dep@example.com')
        self.assertEqual(set(contract.notifications.values_list('status', flat=True)), {'sent'})

    def test_provider_errors_are_retried_then_given_up(self):
        contract = self.create(email='')
        with patch('contracts.notifications.EskizSMS') as eskiz, self.assertLogs('contracts.notifications'):
            eskiz.return_value.send_sms.side_effect = HTTPError(message='timeout')
            self.assertEqual(notifications.deliver_due(), (0, 1))
            sms = contract.notifications.get()
            self.assertEqual((sms.status, sms.attempts), ('pending', 1))
            self.assertGreater(sms.next_attempt_at, timezone.now())
            self.assertEqual(notifications.deliver_due(), (0, 0))  # not due yet
            for _ in range(notifications.MAX_ATTEMPTS - 1):
                Notification.objects.update(next_attempt_at=timezone.now())
                notifications.deliver_due()
        sms.refresh_from_db()
        self.assertEqual((sms.status, sms.attempts), ('failed', 5))

    def test_only_lasting_errors_are_given_up_at_once(self):
        self.create(email='')
        for error, status in (
            (BadRequest(message='Bad Gateway', status_code=502), 'pending'),
            (BadRequest(message='Too Many Requests', status_code=429), 'pending'),
            (BadRequest(message='wrong phone', status_code=400), 'failed'),
            (smtplib.SMTPRecipientsRefused({'a@b.uz': (452, b'mailbox full')}), 'pending'),
            (smtplib.SMTPRecipientsRefused({'a@b.uz': (550, b'no such user')}), 'failed'),
        ):
            Notification.objects.update(status='pending', attempts=0, next_attempt_at=timezone.now())
            with patch('contracts.notifications.EskizSMS') as eskiz, self.assertLogs('contracts.notifications'):
                eskiz.return_value.send_sms.side_effect = error
                notifications.deliver_due()
            self.assertEqual(Notification.objects.get().status, status, error)

    def test_new_messages_go_before_repeated_ones(self):
        self.create(phone_number='')
        Notification.objects.update(attempts=1, next_attempt_at=timezone.now() - timedelta(hours=1))
        self.create(email='')
        with patch('contracts.notifications.EskizSMS') as eskiz:
            notifications.deliver_due(limit=1)
        eskiz.return_value.send_sms.assert_called_once()

    def test_one_failure_does_not_stop_the_others(self):
        contract = self.create()
        with patch('contracts.notifications.EskizSMS'), self.assertLogs('contracts.notifications'), \
             patch('contracts.notifications.EmailMessage.send', side_effect=smtplib.SMTPAuthenticationError(535, b'no')):
            self.assertEqual(notifications.deliver_due(), (1, 1))
        self.assertEqual(contract.notifications.get(channel='email').status, 'pending')

    def test_department_without_email_fails_clearly_and_can_be_resent(self):
        Department.objects.update(email=None)
        contract = self.create(phone_number='')
        with self.assertLogs('contracts.notifications'):
            notifications.deliver_due()
        email = contract.notifications.get()
        self.assertEqual((email.status, email.attempts), ('failed', 1))
        url = reverse('contracts:resend_notification', args=[email.pk])
        self.assertContains(self.detail(contract), url)

        Department.objects.update(email='dep@example.com')
        Client_company.objects.update(email='corrected@example.com')
        self.client.post(url)
        notifications.deliver_due()
        self.assertEqual(mail.outbox[0].to, ['corrected@example.com'])

    @override_settings(EMAIL_HOST_PASSWORD='p', EMAIL_HOST_USER='site@roadstar.uz')
    def test_site_mailbox_sends_in_the_name_of_an_organisation_without_gmail(self):
        def sent(**department):
            mail.outbox.clear()
            Department.objects.update(**department)
            self.create(phone_number='')
            self.assertEqual(notifications.deliver_due(), (1, 0))
            headers = mail.outbox[0].message()
            self.assertTrue(mail.outbox[0].attachments[0][1].startswith(b'%PDF'))
            return [parseaddr(str(make_header(decode_header(headers.get(name, ''))))) for name in ('From', 'Reply-To')]

        nobody = ('', '')
        self.assertEqual(sent(), [('', 'dep@example.com'), nobody])
        name = self.department.department_name
        self.assertEqual(sent(app_password=None), [(name, 'site@roadstar.uz'), ('', 'dep@example.com')])
        self.assertEqual(sent(email=None, app_password='secret'), [(name, 'site@roadstar.uz'), nobody])
        self.assertEqual(sent(department_name='«ЙЎЛ ЮЛДУЗИ» МЧЖ')[0], ('«ЙЎЛ ЮЛДУЗИ» МЧЖ', 'site@roadstar.uz'))
        self.assertEqual(sent(department_name=None)[0], ('', 'site@roadstar.uz'))

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend', EMAIL_HOST='mail.example.com', EMAIL_PORT=465,
        EMAIL_USE_SSL=True, EMAIL_USE_TLS=False, EMAIL_HOST_USER='site@roadstar.uz', EMAIL_HOST_PASSWORD='p')
    def test_every_mailbox_has_its_own_server_and_password(self):
        self.create(phone_number='')
        with patch('smtplib.SMTP') as gmail, patch('smtplib.SMTP_SSL') as site:
            self.assertEqual(notifications.deliver_due(), (1, 0))
            site.assert_not_called()
            self.assertEqual(gmail.call_args.args, ('smtp.gmail.com', 587))
            gmail.return_value.login.assert_called_once_with('dep@example.com', 'secret')
        Department.objects.update(app_password='')
        self.create(phone_number='')
        with patch('smtplib.SMTP') as gmail, patch('smtplib.SMTP_SSL') as site:
            self.assertEqual(notifications.deliver_due(), (1, 0))
            gmail.assert_not_called()
            self.assertEqual(site.call_args.args, ('mail.example.com', 465))
            site.return_value.login.assert_called_once_with('site@roadstar.uz', 'p')
            sender, recipients, _message = site.return_value.sendmail.call_args.args
            self.assertEqual((parseaddr(sender)[1], recipients), ('site@roadstar.uz', ['client@example.com']))

    @override_settings(EMAIL_HOST_PASSWORD='p')
    def test_trouble_with_the_site_mailbox_names_the_setting(self):
        Department.objects.update(app_password='')
        self.create(phone_number='')
        for error, setting in (
            (smtplib.SMTPAuthenticationError(535, b'Incorrect authentication data'), 'SITE_EMAIL_PASSWORD'),
            (ssl.SSLCertVerificationError('Hostname mismatch'), 'SITE_EMAIL_HOST'),
            (TimeoutError('timed out'), 'SITE_EMAIL_HOST'),
        ):
            Notification.objects.update(attempts=0, next_attempt_at=timezone.now())
            with patch('django.core.mail.backends.locmem.EmailBackend.open', side_effect=error), \
                 self.assertLogs('contracts.notifications') as log:
                notifications.deliver_due()
            email = Notification.objects.get()
            self.assertEqual(email.status, 'pending')
            self.assertIn(setting, email.last_error)
            self.assertIn(type(error).__name__, log.output[0])

    def test_sending_the_sms_again_leaves_the_email_alone(self):
        contract = self.create()
        with patch('contracts.notifications.EskizSMS') as eskiz, self.assertLogs('contracts.notifications'):
            eskiz.return_value.send_sms.side_effect = [BadRequest(message='no money', status_code=400), None]
            notifications.deliver_due()
            for _ in range(2):  # the second click finds nothing to do
                self.client.post(reverse('contracts:resend_notification', args=[contract.notifications.get(channel='sms').pk]))
                notifications.deliver_due()
        self.assertEqual(eskiz.return_value.send_sms.call_count, 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_message_that_may_have_arrived_is_not_sent_twice(self):
        """The staff decide. An error before the message is handed over is repeated as usual."""
        self.create(phone_number='')
        self.create(email='')
        lost = smtplib.SMTPServerDisconnected('Connection unexpectedly closed')

        def sms_error(cause):
            def send(*args, **kwargs):
                try:
                    raise cause
                except httpx.HTTPError as exc:
                    raise HTTPError(message=str(exc))
            return send

        email, client = 'django.core.mail.backends.locmem.EmailBackend', 'contracts.notifications.EskizSMS'
        for channel, target, cause, status in (
            ('email', f'{email}.send_messages', lost, 'failed'),
            ('email', f'{email}.open', lost, 'pending'),
            ('sms', 'send_sms', sms_error(httpx.ReadTimeout('timed out')), 'failed'),
            ('sms', 'send_sms', sms_error(httpx.ConnectTimeout('timed out')), 'pending'),
            ('sms', 'token.get', sms_error(httpx.ReadTimeout('timed out')), 'pending'),
        ):
            Notification.objects.update(status='sent')
            message = Notification.objects.get(channel=channel)
            Notification.objects.filter(pk=message.pk).update(status='pending', attempts=0, next_attempt_at=timezone.now())
            with self.subTest(target=target, cause=cause), patch(client) as eskiz, self.assertLogs('contracts.notifications'):
                if channel == 'sms':
                    eskiz.return_value.configure_mock(**{f'{target}.side_effect': cause})
                    notifications.deliver_due()
                else:
                    with patch(target, side_effect=cause):
                        notifications.deliver_due()
                message.refresh_from_db()
                self.assertEqual(message.status, status)
                self.assertIn('yetib borgan' if status == 'failed' else "bog'lanib bo'lmadi", message.last_error)

    def test_reasons_are_written_for_the_staff(self):
        contract = self.create()
        email, sms = contract.notifications.order_by('pk')
        for message, error, reason in (
            (sms, InvalidCredentials(message='Invalid credentials', status_code=401), 'ESKIZ_PASSWORD'),
            (email, smtplib.SMTPAuthenticationError(535, b'5.7.8 Username and Password not accepted'), 'app parolini'),
            (email, smtplib.SMTPRecipientsRefused({'a@b.uz': (550, b'no such user')}), 'Manzilni tekshiring'),
        ):
            with self.assertLogs('contracts.notifications') as log:
                notifications._record_failure(message, error)
            self.assertIn(reason, message.last_error)
            self.assertIn(type(error).__name__, log.output[0])  # the provider's own words

    def test_eskiz_gets_more_than_the_five_seconds_of_the_library(self):
        with eskiz_request.httpx.Client() as client:
            self.assertEqual((client.timeout.connect, client.timeout.read), (10, 20))

    def test_message_of_a_killed_process_is_left_to_the_staff(self):
        self.create(phone_number='')
        Notification.objects.update(status='sending', attempts=1, locked_at=timezone.now())
        self.assertEqual(notifications.deliver_due(), (0, 0))
        Notification.objects.update(locked_at=timezone.now() - timedelta(minutes=11))
        with self.assertLogs('contracts.notifications'):
            self.assertEqual(notifications.deliver_due(), (0, 1))
        self.assertEqual(Notification.objects.get().status, 'failed')
        self.assertFalse(mail.outbox)

    def test_deleted_contract_is_not_sent(self):
        contract = self.create(phone_number='')
        ContractNew.objects.update(deleted=True)
        with self.assertLogs('contracts.notifications'):
            notifications.deliver_due()
        self.assertEqual(contract.notifications.get().status, 'failed')
        self.assertFalse(mail.outbox)

    def test_missing_sms_key(self):
        contract = self.create(email='')
        with override_settings(ESKIZ_PASSWORD=''), self.assertLogs('contracts.notifications'):
            notifications.deliver_due()
        self.assertIn('ESKIZ_PASSWORD', contract.notifications.get().last_error)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class YearlyNumbersTests(Fixtures, TestCase):
    """The numbers of every department start from 1 each year, and nobody has to change anything for it."""
    MIDNIGHT = datetime.fromisoformat('2026-12-31T19:00:00+00:00')  # midnight in Tashkent, in UTC like timezone.now()
    OLD_YEAR, NEW_YEAR = date(2026, 12, 31), date(2027, 1, 1)

    def setUp(self):
        super().setUp()
        self.other = Department.objects.create(department_name='Boshqa', tin_number='311111111', category='1')
        for department, code in ((self.department, '102'), (self.other, '7')):
            ContractNew.objects.create(partner=department, code=code, created_date=date(2026, 12, 30))

    def create_at(self, *clock, department=None):
        """A contract made while the clock shows these moments, and the last of them from then on."""
        readings = itertools.chain(clock, itertools.repeat(clock[-1]))
        with patch('django.utils.timezone.now', side_effect=readings):
            contract = create_contract(self.user, department or self.department, self.post(), 'company')
        contract.refresh_from_db()
        return contract.code, contract.created_date

    def test_new_year_begins_at_midnight_in_tashkent(self):
        second = timedelta(seconds=1)
        self.assertEqual(self.create_at(self.MIDNIGHT - second), ('103', self.OLD_YEAR))
        self.assertEqual(self.create_at(self.MIDNIGHT), ('1', self.NEW_YEAR))
        self.assertEqual(self.create_at(self.MIDNIGHT + second), ('2', self.NEW_YEAR))
        self.assertEqual(self.create_at(self.MIDNIGHT + second, department=self.other), ('1', self.NEW_YEAR))
        self.assertEqual(list(ContractNew.objects.order_by('pk').values_list('code', flat=True)),
                         ['102', '7', '103', '1', '2', '1'])

    def test_number_and_date_agree_when_midnight_passes_during_the_save(self):
        for readings in range(1, 8):
            with self.subTest(readings=readings), transaction.atomic():
                self.assertIn(
                    self.create_at(*[self.MIDNIGHT - timedelta(microseconds=1)] * readings, self.MIDNIGHT),
                    [('103', self.OLD_YEAR), ('1', self.NEW_YEAR)])
                transaction.set_rollback(True)


class ThreadTestCase(Fixtures, TransactionTestCase):
    def in_threads(self, target, count):
        errors = []

        def run(i):
            try:
                target(i)
            except Exception as exc:
                errors.append(exc)
            finally:
                connection.close()
        threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])

    def create_at_once(self, count):
        def create(i):
            create_contract(self.user, self.department, self.post(tin_number=str(100000000 + i)), 'company')
        self.in_threads(create, count)


@override_settings(NOTIFICATIONS_BACKGROUND=True, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p')
class BackgroundTests(ThreadTestCase):
    """The site sends and repeats messages by itself, without cron."""

    def setUp(self):
        super().setUp()
        eskiz = patch('contracts.notifications.EskizSMS')
        self.send_sms = eskiz.start().return_value.send_sms
        self.addCleanup(eskiz.stop)
        self.start_process()

    def start_process(self):
        """From here on, behave like a web process that has just started."""
        self.worker = notifications.Worker()
        for name, value in (('worker', self.worker), ('_next_check', 0)):
            patcher = patch.object(notifications, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.worker.stop)

    def wait_for(self, **counts):
        """Wait until exactly these numbers of messages have these statuses."""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            statuses = list(Notification.objects.values_list('status', flat=True))
            if {status: statuses.count(status) for status in set(statuses)} == counts:
                return
            time.sleep(0.02)
        self.fail(f"expected {counts}, have {statuses}")

    def test_request_does_not_wait_for_a_slow_provider(self):
        answer = threading.Event()
        self.send_sms.side_effect = lambda *args, **kwargs: answer.wait(20)
        contract = self.create(email='')  # returns although no answer has come yet
        self.wait_for(sending=1)
        self.assertEqual(self.detail(contract).status_code, 200)
        answer.set()
        self.wait_for(sent=1)

    def test_failed_message_is_repeated_without_a_visit(self):
        self.send_sms.side_effect = [HTTPError(message='timeout'), HTTPError(message='timeout'), None]
        with patch.object(notifications, 'RETRY_DELAYS', [timedelta(seconds=0.3)] * 4), \
             self.assertLogs('contracts.notifications'):
            self.create()
            self.wait_for(sent=2)
        self.assertEqual(self.send_sms.call_count, 3)
        self.assertEqual(len(mail.outbox), 1)

    def test_next_visit_sends_what_a_stopped_process_left(self):
        with override_settings(NOTIFICATIONS_BACKGROUND=False):
            self.create()
        # The process was killed while it was sending the SMS.
        Notification.objects.filter(channel='sms').update(status='sending', locked_at=timezone.now())
        self.client.logout()
        with patch.object(notifications, 'STALE_AFTER', timedelta(seconds=1)), self.assertLogs('contracts.notifications'):
            self.client.get(reverse('users:login'))
            self.wait_for(sent=1, sending=1)
            self.wait_for(sent=1, failed=1)  # it may have arrived
        self.send_sms.assert_not_called()

    def test_new_process_sends_waiting_messages_without_a_visit(self):
        with override_settings(NOTIFICATIONS_BACKGROUND=False):
            self.create()
        runpy.run_module('roadstar_project.wsgi')
        self.wait_for(sent=2)

    def test_visits_look_at_the_queue_once_a_minute(self):
        with patch.object(self.worker, 'wake') as wake, patch.object(notifications, 'time') as clock:
            for now, looks in ((1000, 1), (1001, 1), (1059, 1), (1060, 2), (1061, 2)):
                clock.monotonic.return_value = now
                self.client.get(reverse('users:login'))
                self.assertEqual(wake.call_count, looks, now)

    def test_restart_finishes_the_message_being_sent(self):
        answer = threading.Event()
        self.send_sms.side_effect = lambda *args, **kwargs: answer.wait(20)
        with override_settings(NOTIFICATIONS_BACKGROUND=False):
            for i in range(3):
                self.create(email='', tin_number=str(100000000 + i))
        self.worker.wake()
        self.wait_for(sending=1, pending=2)
        threading.Timer(0.3, answer.set).start()
        self.worker.stop()
        self.assertEqual(Notification.objects.filter(status='sent').count(), 1)
        self.wait_for(sent=1, pending=2)
        self.start_process()
        self.client.get(reverse('users:login'))
        self.wait_for(sent=3)
        self.assertEqual(self.send_sms.call_count, 3)

    def test_database_error_does_not_end_delivery_for_good(self):
        with patch.object(notifications, 'deliver_due', side_effect=DatabaseError), \
             self.assertLogs('contracts.notifications', 'ERROR'):
            self.create()
            [t.join(20) for t in threading.enumerate() if t.name == 'notifications']
        self.wait_for(pending=2)
        self.worker.wake()
        self.wait_for(sent=2)

    def test_many_contracts_are_sent_one_by_one_and_once(self):
        busy = threading.Lock()

        def send(*args, **kwargs):
            if not busy.acquire(blocking=False):
                raise RuntimeError("two threads are sending")
            time.sleep(0.02)
            busy.release()
        self.send_sms.side_effect = send
        self.create_at_once(8)
        self.wait_for(sent=16)
        self.assertEqual((self.send_sms.call_count, len(mail.outbox)), (8, 8))

    @override_settings(NOTIFICATIONS_BACKGROUND=False)
    def test_switched_off(self):
        self.create()
        self.assertIsNone(self.worker._thread)
        self.wait_for(pending=2)


@override_settings(ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p')
class ConcurrencyTests(ThreadTestCase):
    @override_settings(NOTIFICATIONS_BACKGROUND=False)
    def test_simultaneous_contracts_get_different_numbers(self):
        """Also the first contracts of a year, when there is no number yet to continue from."""
        last_year = timezone.localdate().replace(month=1, day=1) - timedelta(days=1)
        ContractNew.objects.create(partner=self.department, code='102', created_date=last_year)
        self.create_at_once(8)
        codes = sorted(int(c) for c in ContractNew.objects.exclude(created_date=last_year).values_list('code', flat=True))
        self.assertEqual(codes, list(range(1, 9)))

    @override_settings(NOTIFICATIONS_BACKGROUND=False)
    def test_two_workers_never_send_the_same_message(self):
        for i in range(6):
            self.create(email='', tin_number=str(100000000 + i))
        with patch('contracts.notifications.EskizSMS') as eskiz:
            send_sms = eskiz.return_value.send_sms  # made before the threads start, or each could count on its own copy
            self.in_threads(lambda i: notifications.deliver_due(), 4)
        self.assertEqual(send_sms.call_count, 6)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class PageTests(Fixtures, TestCase):
    def test_vat_on_page_matches_pdf(self):
        contract = self.create(**{'product[]': ['2'], 'cost[]': ['1120'], 'amount[]': ['1']})
        self.assertContains(self.detail(contract), '120.00')
        self.assertNotContains(self.detail(contract), '134.40')

    def test_cancelled_contract_without_qr_opens(self):
        contract = self.create(is_public='')
        self.client.post(reverse('contracts:cancel', args=[contract.pk]))
        self.assertEqual(self.detail(contract).status_code, 200)
        self.assertEqual(contract.notifications.filter(body__contains='bekor qilindi').count(), 1)
        response = self.client.post(reverse('contracts:cancel', args=[contract.pk]), follow=True)
        self.assertContains(response, 'alert-danger')

    def test_close_works_without_a_client(self):
        contract = ContractNew.objects.create(partner=self.department, code='1', summ=1)
        self.client.post(reverse('contracts:close', args=[contract.pk]))
        contract.refresh_from_db()
        self.assertTrue(contract.done_deal)

    def test_closing_a_deleted_contract(self):
        contract = ContractNew.objects.create(partner=self.department, code='1', deleted=True)
        response = self.client.post(reverse('contracts:close', args=[contract.pk]))
        self.assertRedirects(response, reverse('contracts:index'))

    def test_documents_accept_any_editor_markup(self):
        contract = self.create()
        ContractContext.objects.create(
            contract=contract, paragraph_number=2, key='text', value=1,
            paragraph_text='<div class="x">Bir&nbsp;<span style="a">ikki <b>uch</div> R&D < 5 <i>x<br>',
        )
        agreement = Agreement.objects.create(contract=contract, code=1, is_public=True)
        token = contract.public_token
        urls = [
            reverse('contracts:pdf', args=[token]),
            reverse('contracts:docx', args=[token]),
            reverse('contracts:canceled_pdf', args=[token]),
            reverse('contracts:agreement_pdf', args=[token, agreement.pk]),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertTrue(response['Content-Disposition'].startswith('attachment; filename'), url)

    def test_missing_agreement_is_404(self):
        contract = self.create()
        for name, args in (('additional', [contract.pk, 99]), ('public_agreement', [contract.pk, 99]),
                           ('agreement_pdf', [contract.public_token, 99]),
                           ('public_agreement_pdf_view', [contract.public_token, 99])):
            self.assertEqual(self.client.get(reverse(f'contracts:{name}', args=args)).status_code, 404)

    def test_public_pdf_needs_no_login(self):
        contract = self.create()
        self.client.logout()
        self.assertEqual(self.client.get(reverse('contracts:public_contract_pdf', args=[contract.public_token])).status_code, 200)

    def test_list_query_count_does_not_grow(self):
        for url in (reverse('contracts:index'), reverse('users:index'), reverse('users:client_company')):
            ContractNew.objects.all().delete()
            self.create(tin_number='100000000')
            with CaptureQueriesContext(connection) as few:
                self.client.get(url)
            for i in range(1, 8):
                self.create(tin_number=str(100000000 + i))
            with CaptureQueriesContext(connection) as many:
                self.client.get(url)
            self.assertEqual(len(few), len(many), url)

    def test_every_page_opens(self):
        contract = self.create()
        self.create('person', pinfl_number='12345678901234')
        company, person = Client_company.objects.get(), Client_Person.objects.get()
        pages = [
            ('users:index', []), ('users:departments', []), ('users:client_company', []),
            ('users:client_person', []), ('users:create_client_yatt', []), ('users:user_profile', []),
            ('users:edit_client_company', [company.pk]), ('users:edit_client_person', [person.pk]),
            ('users:edit_department', [self.department.pk]), ('users:choose_department', []),
            ('products:index', []), ('products:create', []), ('products:edit', [2]), ('sms_gate:index', []),
            ('contracts:index', []), ('contracts:detail', [contract.pk]), ('contracts:context', [contract.pk]),
            ('contracts:create_contract_company', []), ('contracts:create_contract_yatt', []),
            ('contracts:create_contract_person', []), ('contracts:edit_contract_company', [contract.pk]),
            ('contracts:additional', [contract.pk, Agreement.objects.create(contract=contract, code=1).pk]),
            ('users:create_client_company', []), ('users:create_client_person', []), ('users:create_department', []),
        ]
        for name, args in pages:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class ContractListTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.first = self.create(client_name='Alfa Savdo', tin_number='111111111')
        self.second = self.create(client_name='=Beta()', tin_number='222222222', phone_number='+998930000000')
        ContractNew.objects.filter(pk=self.first.pk).update(created_date='2026-01-15')
        ContractNew.objects.filter(pk=self.second.pk).update(created_date='2026-03-20')

    def codes(self, **params):
        response = self.client.get(reverse('contracts:index'), params)
        self.assertEqual(response.status_code, 200)
        return [contract.code for contract in response.context['page']]

    def test_search(self):
        self.assertEqual(self.codes(), ['2', '1'])
        self.assertEqual(self.codes(q='savdo alfa'), ['1'])
        self.assertEqual(self.codes(q='222222222'), ['2'])
        self.assertEqual(self.codes(q='99893'), ['2'])
        self.assertEqual(self.codes(q='yoq'), [])

    def test_period_in_the_new_and_the_old_form(self):
        self.assertEqual(self.codes(**{'from': '2026-01-01', 'to': '2026-01-31'}), ['1'])
        self.assertEqual(self.codes(**{'from': '2026-01-31', 'to': '2026-01-01'}), ['1'])
        self.assertEqual(self.codes(date_range='2026-03-01 to 2026-03-31'), ['2'])
        self.assertEqual(self.codes(**{'from': '2026-02-31'}), ['2', '1'])

    def test_status_tabs(self):
        self.client.post(reverse('contracts:close', args=[self.first.pk]))
        self.client.post(reverse('contracts:cancel', args=[self.second.pk]))
        self.assertEqual(self.codes(contract_status='closed'), ['1'])
        self.assertEqual(self.codes(contract_status='canceled'), ['2'])
        self.assertEqual(self.codes(contract_status='open'), [])

    def test_old_contracts_are_reachable_by_page(self):
        for i in range(25):
            self.create(tin_number=str(300000000 + i))
        self.assertEqual(self.codes(page=2), ['2', '1'])
        self.assertEqual(self.codes(page=99), ['2', '1'])

    def test_other_departments_stay_hidden(self):
        other = Department.objects.create(department_name='Boshqa', tin_number='399999999', category='1')
        ContractNew.objects.filter(pk=self.first.pk).update(partner=other)
        self.assertEqual(self.codes(), ['2'])
        found = self.client.get(reverse('users:global_search'), {'q': '1'}).json()['results']
        self.assertNotIn('№ 1', [row['title'] for row in found])

    def test_excel_export_follows_the_filter_and_has_no_formulas(self):
        response = self.client.get(reverse('contracts:index'), {'export': 'xlsx', 'q': 'beta'})
        sheet = load_workbook(BytesIO(response.content)).active
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual((sheet['A2'].value, sheet['D2'].value, sheet['D2'].data_type), ('2', '=Beta()', 's'))
        self.assertEqual(sheet['G2'].value, 4500000)

    def test_dashboard_numbers(self):
        self.client.post(reverse('contracts:close', args=[self.second.pk]))
        ContractNew.objects.update(created_date=timezone.localdate())
        totals = self.client.get(reverse('users:index')).context['totals']
        self.assertEqual((totals['month_count'], totals['month_summ']), (2, 9000000))
        self.assertEqual((totals['open_count'], totals['closed_count'], totals['closed_summ']), (1, 1, 4500000))
        response = self.client.get(reverse('users:index'))
        self.assertEqual(response.context['top_products'][0]['pieces'], 6)
        self.assertEqual((response.context['monthly'][-1]['open'], response.context['monthly'][-1]['closed']), (1, 1))


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class ContractFormTests(Fixtures, TestCase):
    def test_copy_brings_the_client_and_the_items(self):
        contract = self.create(client_name='Alfa Savdo')
        Mahsulot.objects.update(deleted=True)  # still offered, because the copied contract has it
        response = self.client.get(reverse('contracts:create_contract_company'), {'copy': contract.pk})
        self.assertContains(response, 'value="Alfa Savdo"')
        self.assertEqual([(row['id'], row['cost']) for row in response.context['rows']], [(2, 1000000), (2, 2500000)])
        self.assertEqual([product['id'] for product in response.context['products']], [2])

    def choose_another(self):
        other = Department.objects.create(department_name='Boshqa', tin_number='311111111', category='1')
        UserProfile.objects.filter(user=self.user).update(department=other)
        return other

    def test_editing_keeps_the_organisation_and_the_number(self):
        contract = self.create()
        url = reverse('contracts:edit_contract_company', args=[contract.pk])
        note = 'nomidan tuzilgan'  # whose contract it is, shown only while another organisation is chosen
        for page in (self.detail(contract), self.client.get(url)):
            self.assertNotContains(page, note)
        other = self.choose_another()
        for page in (self.detail(contract), self.client.get(url)):
            self.assertContains(page, note)
        self.client.post(url, self.form(
            client_id=contract.client_company_id, **{'product[]': ['2'], 'cost[]': ['500'], 'amount[]': ['1']}))
        contract.refresh_from_db()
        self.assertEqual((contract.partner, contract.code, contract.summ), (self.department, '1', 500))
        first = self.create()
        self.assertEqual((first.partner, first.code), (other, '1'))

    def test_editing_a_contract_whose_organisation_was_deleted(self):
        contract = self.create()
        ContractNew.objects.update(partner=None)
        self.assertEqual(self.detail(contract).status_code, 200)
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]), self.form())
        contract.refresh_from_db()
        self.assertEqual(contract.partner, self.department)

    def test_organisation_changed_while_the_form_was_open(self):
        url = reverse('contracts:create_contract_company')
        field = '<input type="hidden" name="department" value="%s">'
        self.assertContains(self.client.get(url), field % self.department.pk, html=True)
        other = self.choose_another()
        response = self.client.post(url, self.form(department=self.department.pk), follow=True)
        self.assertFalse(ContractNew.objects.exists())
        self.assertContains(response, 'data-message="danger"')  # contract-form.js puts the typed values back
        self.assertContains(response, field % other.pk, html=True)
        self.assertEqual(self.create(department=other.pk).partner, other)

    def test_contract_for_a_chosen_client(self):
        client = Client_company.objects.create(client_name='Gamma', tin_number='444444444')
        url = reverse('contracts:create_contract_company')
        self.assertContains(self.client.get(url, {'client': client.pk}), 'value="Gamma"')
        for wrong in ('999999', 'abc', ''):
            self.assertEqual(self.client.get(url, {'client': wrong, 'copy': wrong}).status_code, 200)

    def test_archived_products_are_not_offered(self):
        Mahsulot.objects.filter(pk=1).update(deleted=True)
        response = self.client.get(reverse('contracts:create_contract_company'))
        self.assertEqual([product['id'] for product in response.context['products']], [2])

    def test_agreement_needs_a_clause(self):
        contract = self.create()
        url = reverse('contracts:add_additional', args=[contract.pk])
        self.assertContains(self.client.get(url), 'data-field-name="text_2_1" hidden')
        for nothing in ({}, {'text_2_1': '  '}):
            self.assertContains(self.client.post(url, nothing), 'Hech narsa o&#x27;zgarmadi')
        self.assertFalse(Agreement.objects.exists())
        response = self.client.post(url, {'text_2_1': 'Yangi matn'}, follow=True)
        self.assertContains(response, 'Yangi matn')

    def test_clause_text_cannot_carry_a_script(self):
        contract = self.create()
        ContractNew.objects.filter(pk=contract.pk).update(sections=None)  # a contract from before the points editor
        ContractContext.objects.create(contract=contract, paragraph_number=2, key='text', value=1,
                                       paragraph_text='<b>Matn</b><script>alert(1)</script><img src=x onerror=alert(2)>')
        for name, args in (('detail', [contract.pk]), ('context', [contract.pk])):
            page = self.client.get(reverse(f'contracts:{name}', args=args)).content.decode()
            self.assertIn('<b>Matn</b>', page, name)
            self.assertNotIn('<script>alert(1)', page, name)
            self.assertNotIn('onerror', page, name)

    def test_formatted_clause_on_the_page_in_pdf_and_in_word(self):
        contract = self.create()
        page = self.client.get(reverse('contracts:context', args=[contract.pk]))
        self.assertContains(page, 'data-cmd="italic"', 1)  # one row of buttons for all points
        plain = plain_sections(contract_sections(contract))
        sections = editor_text(page)
        sections[0]['clauses'][1]['text'] = RICH_TEXT
        self.assertRedirects(self.save_text(contract, page, sections), reverse('contracts:detail', args=[contract.pk]))
        contract.refresh_from_db()
        # every other point keeps its text to the letter
        plain[0]['clauses'][1]['text'] = clean_clause(RICH_TEXT)
        self.assertEqual(contract.sections, plain)

        html = self.detail(contract).content.decode()
        self.assertIn('2.2. Oddiy <b>qalin</b> <i>kursiv</i> <u>chiziq</u> <s>usti</s>', html)
        self.assertIn('<ol><li>birinchi</li><li>ikkinchi<br/>davomi</li></ol>oxiri', html)

        pdf = self.client.get(reverse('contracts:pdf', args=[contract.public_token]))
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertIn(b'TimesNewRomanPS-ItalicMT', pdf.content)
        self.assertIn(b'TimesNewRomanPS-BoldItalicMT', pdf.content)

        word = self.client.get(reverse('contracts:docx', args=[contract.public_token]))
        paragraphs = Document(BytesIO(word.content)).paragraphs
        lines = [p.text for p in paragraphs]
        start = lines.index('2.2. Oddiy qalin kursiv chiziq usti ikkalasi m2 H2O')
        self.assertEqual(lines[start + 1:start + 7], ['•\tbir', '•\tikki', 'markaz', '1.\tbirinchi', '2.\tikkinchi\ndavomi', 'oxiri'])
        self.assertTrue(lines[start + 7].startswith('2.3. '))
        runs = {run.text: run for run in paragraphs[start].runs}
        self.assertTrue(runs['qalin'].bold and runs['kursiv'].italic and runs['chiziq'].underline and runs['usti'].font.strike)
        self.assertTrue(runs['ikkalasi'].bold and runs['ikkalasi'].italic)

    def test_formatted_agreement(self):
        contract = self.create()
        self.client.post(reverse('contracts:add_additional', args=[contract.pk]), {'text_2_1': RICH_TEXT, 'text_3_1': ' <br> '})
        agreement = Agreement.objects.get(contract=contract)
        page = self.client.get(reverse('contracts:additional', args=[contract.pk, agreement.pk]))
        self.assertContains(page, '2.1. Oddiy <b>qalin</b> <i>kursiv</i>')
        self.assertNotContains(page, '3.1. ')

    def test_steps_of_the_contract_and_the_lorry(self):
        contract = self.create()
        page = self.detail(contract)
        self.assertContains(page, 'class="road-truck" aria-hidden="true"')
        self.assertContains(page, 'roadstar/js/road-truck.js')

    def test_canceled_pdf_opens_for_the_client_only_when_canceled(self):
        contract = self.create()
        url = reverse('contracts:canceled_pdf', args=[contract.public_token])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        ContractNew.objects.filter(pk=contract.pk).update(canceled=True)
        self.assertEqual(self.client.get(url).status_code, 200)


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class PointsEditorTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.create()

    def page(self):
        return self.client.get(reverse('contracts:context', args=[self.contract.pk]))

    def stored(self):
        self.contract.refresh_from_db()
        return self.contract.sections

    def numbers(self):
        return [clause['number'] for section in contract_sections(self.contract) for clause in section['clauses']]

    def test_texts_changed_before_the_editor_stay(self):
        old = {'contract': self.contract, 'value': 1}
        ContractNew.objects.filter(pk=self.contract.pk).update(sections=None)  # as contracts were made then
        ContractContext.objects.create(contract=self.contract, paragraph_number=2, key='text', value=3, paragraph_text='Eski <i>matn</i>')
        ContractContext.objects.create(**old, paragraph_number=6, key='header', paragraph_text='QOSHIMCHA')
        ContractContext.objects.create(**old, paragraph_number=6, key='text', paragraph_text='Oltinchi')
        ContractNew.objects.filter(pk=self.contract.pk).update(paragraph_numbers=[2, 3, 4, 5, 6])
        page = self.page()
        self.assertContains(page, '>Eski matn</div>')
        detail = self.client.get(reverse('contracts:detail', args=[self.contract.pk]))
        for text in ('2.3. Eski matn', '6. QOSHIMCHA', '6.1. Oltinchi', '7. ТОМОНЛАРНИНГ'):
            self.assertContains(detail, text)

        # opening and saving without a change stores nothing
        self.save_text(self.contract, page, editor_text(page))
        self.assertIsNone(self.stored())
        self.assertFalse(ActivityLog.objects.filter(event='edit', label__startswith=f'№ {self.contract.code},').exists())

        # a change in one point does not touch the others
        sections = editor_text(page)
        sections[4]['clauses'][0]['text'] = 'Yangi oltinchi'
        self.save_text(self.contract, page, sections)
        self.assertEqual(self.stored()[0]['clauses'][2]['text'], 'Eski <i>matn</i>')
        self.assertEqual(self.contract.sections[4]['clauses'], [{'text': 'Yangi oltinchi', 'std': None}])
        self.assertTrue(ActivityLog.objects.filter(event='edit', label__startswith=f'№ {self.contract.code},').exists())

    def test_order_gives_the_numbers_everywhere(self):
        page = self.page()
        sections = editor_text(page)
        self.assertEqual(self.numbers()[:5], ['2.1', '2.2', '2.3', '2.4', '3.1'])
        moved = sections.pop(1)
        sections[0]['clauses'] = [{'text': 'Birinchi', 'std': None}, sections[0]['clauses'][3]]
        sections += [moved, {'header': 'YANGI', 'std': None, 'clauses': [{'text': 'Oxirgi', 'std': '99.9'}]}]
        self.save_text(self.contract, page, sections)
        self.assertIsNone(self.stored()[-1]['clauses'][0]['std'])
        self.assertEqual(self.numbers()[:3], ['2.1', '2.2', '3.1'])

        detail = self.client.get(reverse('contracts:detail', args=[self.contract.pk]))
        for text in ('2.1. Birinchi', '5. ТОМОНЛАРНИНГ ЖАВОБГАРЛИГИ.', '6.1. Oxirgi', '7. ТОМОНЛАРНИНГ ЮРИДИК'):
            self.assertContains(detail, text)
        word = self.client.get(reverse('contracts:docx', args=[self.contract.public_token]))
        lines = [paragraph.text for paragraph in Document(BytesIO(word.content)).paragraphs]
        for text in ('2.1. Birinchi', '6. YANGI', '6.1. Oxirgi'):
            self.assertIn(text, lines)
        self.assertTrue(any(line.startswith('7. ТОМОНЛАРНИНГ ЮРИДИК') for line in lines))
        self.assertEqual(self.client.get(reverse('contracts:pdf', args=[self.contract.public_token])).status_code, 200)
        # an additional agreement starts from the edited text
        agreement = self.client.get(reverse('contracts:add_additional', args=[self.contract.pk]))
        self.assertContains(agreement, 'data-field-name="text_6_1"')
        self.assertContains(agreement, '>Oxirgi</div>')

    def test_wrong_text_is_refused_and_nothing_is_stored(self):
        page = self.page()
        good = editor_text(page)[0]
        for wrong in ('', '{', '[]', '[1]', '{"a": 1}', json.dumps([{'header': 'A'}]),
                      json.dumps([{**good, 'header': '  '}]), json.dumps([{**good, 'clauses': []}]),
                      json.dumps([{**good, 'clauses': [{'text': '<br> ', 'std': None}]}])):
            data = {'version': page.context['version'], 'sections': wrong}
            self.assertContains(self.client.post(reverse('contracts:context', args=[self.contract.pk]), data), 'alert-danger')
            self.assertEqual(self.client.post(reverse('contracts:preview_context', args=[self.contract.pk]), data).status_code, 400)
        self.assertEqual(self.stored(), standard_sections())

    def test_two_people_at_once(self):
        first, second = self.page(), self.page()
        mine, theirs = editor_text(first), editor_text(second)
        theirs[0]['clauses'][0]['text'] = 'Ularniki'
        self.save_text(self.contract, second, theirs)
        mine[0]['clauses'][1]['text'] = 'Meniki'
        answer = self.save_text(self.contract, first, mine)
        self.assertContains(answer, 'boshqa xodim')
        self.assertContains(answer, '>Meniki</div>')
        self.assertEqual(self.stored()[0]['clauses'][0]['text'], 'Ularniki')
        self.save_text(self.contract, answer, mine)
        self.assertEqual(self.stored()[0]['clauses'][1]['text'], 'Meniki')

    def test_preview_saves_nothing(self):
        page = self.page()
        sections = editor_text(page)
        sections[0]['clauses'][0]['text'] = 'Sinov <script>alert(1)</script><b>matni</b>'
        preview = self.save_text(self.contract, page, sections, 'preview_context')
        self.assertContains(preview, '2.1. Sinov <b>matni</b>')
        self.assertNotContains(preview, 'alert(1)')
        self.assertEqual(self.stored(), standard_sections())

    def test_only_an_open_contract_can_be_edited(self):
        page = self.page()
        ContractNew.objects.filter(pk=self.contract.pk).update(done_deal=True)
        sections = editor_text(page)
        sections[0]['header'] = 'BOSHQA'
        self.assertRedirects(self.save_text(self.contract, page, sections), reverse('contracts:detail', args=[self.contract.pk]))
        self.assertEqual(self.stored(), standard_sections())

    def test_saved_clauses(self):
        save = reverse('contracts:save_clause')
        first = self.client.post(save, {'text': 'Tayyor <b>band</b><img src=x onerror=alert(1)>'}).json()
        self.assertEqual(first['html'], 'Tayyor <b>band</b>')
        self.assertEqual(self.client.post(save, {'text': 'Tayyor <b>band</b>'}).json(), first)  # no second copy
        self.assertEqual(self.client.post(save, {'text': ' <br> '}).status_code, 400)
        self.assertEqual(self.page().context['saved'], [first])
        self.client.post(reverse('contracts:delete_clause', args=[first['id']]))
        self.assertFalse(SavedClause.objects.exists())

    def test_old_addresses_open_the_editor(self):
        editor = reverse('contracts:context', args=[self.contract.pk])
        for path in (f'/contracts/context/{self.contract.pk}/change/2/', f'/contracts/context/new/{self.contract.pk}/'):
            self.assertRedirects(self.client.get(path), editor)

    def test_version_follows_the_text(self):
        one, two = standard_sections(), standard_sections()
        self.assertEqual(version(one), version(two))
        two[0]['clauses'].reverse()
        self.assertNotEqual(version(one), version(two))


RICH_TEXT = (
    'Oddiy <b>qalin</b> <i>kursiv</i> <u>chiziq</u> <strike>usti</strike> <b><i>ikkalasi</i></b> m<sup>2</sup> H<sub>2</sub>O'
    '<ul><li>bir</li><li>ikki</li></ul><div style="text-align: center;">markaz</div>'
    '<ol><li>birinchi</li><li>ikkinchi<br>davomi</li></ol>oxiri'
)


class HelperTests(TestCase):
    def test_parse_decimal(self):
        for text, expected in [('1000', 1000), ('1 000 000', 1000000), ('1,000,000', 1000000),
                               ('1000,50', 0), ('', 0), ('NaN', 0), ('abc', 0)]:
            self.assertEqual(parse_decimal(text), expected, text)

    def test_old_texts_keep_only_bold_and_lines(self):
        old = 'a <i>b</i> <u>c</u><ul><li>d</li></ul><div style="text-align:center">e</div>f'
        self.assertEqual(simplify_html(old), 'a b cd<br/>e<br/>f')

    def test_editor_text_is_cleaned(self):
        self.assertEqual(clean_clause('<div>a <b>b</b></div><div><br></div>'), 'a <b>b</b>')
        self.assertEqual(clean_clause('a<div>b</div>'), 'a<br/>b')
        self.assertEqual(clean_clause(' <br> '), '')
        self.assertEqual(clean_clause(None), '')
        self.assertEqual(
            clean_clause('<img src=x onerror=alert(1)><script>alert(1)</script><em onclick="x()">a &lt;b&gt;</em>'),
            '<!--rich--><i>a &lt;b&gt;</i>')

    def test_rich_text_survives_saving_again(self):
        once = clean_clause(RICH_TEXT)
        self.assertEqual(clean_clause(once), once)
        self.assertEqual(clean_clause(simplify_html(once)), once)

    def test_simplify_html(self):
        self.assertEqual(simplify_html('<b>a<b>b</b></b><i>c</i>&nbsp;& <br><strong>d'),
                         '<b>ab</b>c\xa0&amp; <br/><b>d</b>')

    def test_amount_in_words(self):
        self.assertEqual(num_to_uz_cyrillic_text(1100000), 'бир миллион юз минг')
        self.assertEqual(num_to_uz_cyrillic_text(2000000000000), 'икки триллион')
