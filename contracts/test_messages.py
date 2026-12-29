"""The bell, the two ticks and the history of e-mails and SMS."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from contracts import notifications
from contracts.models import ContractNew, Notification
from contracts.tests import Fixtures
from users.models import Department, UserProfile


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class MessageTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.contract_of(self.department, '12')
        self.other = Department.objects.create(department_name='Boshqa', tin_number='2', category='1')

    def contract_of(self, department, code, **fields):
        return ContractNew.objects.create(partner=department, code=code, **fields)

    def message(self, contract=None, **fields):
        return Notification.objects.create(**{
            'contract': contract or self.contract, 'channel': 'sms', 'recipient': '+998901234567', 'body': 'matn',
            'status': 'failed', 'last_error': 'xato', 'locked_at': timezone.now(), **fields})

    def bell(self):
        return self.client.get(reverse('users:departments')).context['bell']

    def tick(self, message, **data):
        return self.client.post(reverse('contracts:read_message', args=[message.pk]), data)

    def test_tick_takes_one_message_off_the_bell(self):
        first, second = self.message(), self.message(channel='email', recipient='a@b.uz')
        self.assertEqual([row.pk for row in self.bell()['rows']], [second.pk, first.pk])
        self.assertRedirects(self.tick(first), reverse('contracts:messages'))
        self.assertEqual([row.pk for row in self.bell()['rows']], [second.pk])
        first.refresh_from_db()
        self.assertEqual((first.read_by, first.status), (self.user, 'failed'))
        self.tick(first, undo='1')
        self.assertEqual(self.bell()['count'], 2)

    def test_answer_for_the_script_is_the_new_bell(self):
        first = self.message()
        self.message(recipient='+998907654321')
        page = self.client.post(
            reverse('contracts:read_message', args=[first.pk]), headers={'x-requested-with': 'fetch'})
        self.assertTemplateUsed(page, 'contracts/_bell.html')
        self.assertContains(page, 'data-count="1"')
        self.assertContains(page, '+998907654321')
        self.assertNotContains(page, '+998901234567')

    def test_back_to_the_page_with_the_button_but_not_to_another_site(self):
        message = self.message()
        url = reverse('contracts:read_message', args=[message.pk])
        here = 'http://testserver' + reverse('contracts:index')
        self.assertRedirects(self.client.post(url, headers={'referer': here}), here)
        self.assertRedirects(self.client.post(url, headers={'referer': 'https://example.com/'}), reverse('contracts:messages'))

    def test_the_mark_is_for_the_whole_organisation(self):
        message = self.message()
        colleague = User.objects.create_user('hamkasb')
        UserProfile.objects.create(user=colleague, role='moder', department=self.department)
        self.tick(message)
        self.client.force_login(colleague)
        self.assertEqual(self.bell()['count'], 0)

    def test_messages_of_another_organisation_are_out_of_reach(self):
        foreign = self.message(self.contract_of(self.other, '5'), recipient='+998935555555')
        self.assertEqual(self.bell()['count'], 0)
        self.assertNotContains(self.client.get(reverse('contracts:messages')), '+998935555555')
        self.assertEqual(self.tick(foreign).status_code, 404)
        self.client.post(reverse('contracts:read_all_messages'))
        foreign.refresh_from_db()
        self.assertIsNone(foreign.read_at)

    def test_only_a_failed_message_can_be_marked(self):
        for status in ('pending', 'sending', 'sent'):
            self.assertEqual(self.tick(self.message(status=status)).status_code, 404)
        self.assertEqual(self.client.get(reverse('contracts:read_all_messages')).status_code, 405)
        self.client.logout()
        self.assertEqual(self.tick(self.message()).status_code, 302)
        self.assertFalse(Notification.objects.exclude(read_at=None).exists())

    def test_mark_all_leaves_what_failed_after_the_page_was_opened(self):
        old = self.message(locked_at=timezone.now() - timedelta(minutes=5))
        shown_at = self.bell()['now']
        new = self.message(locked_at=timezone.now() + timedelta(seconds=5))
        self.client.post(reverse('contracts:read_all_messages'), {'shown_at': shown_at.isoformat()})
        self.assertEqual([row.pk for row in self.bell()['rows']], [new.pk])
        old.refresh_from_db()
        self.assertEqual(old.read_by, self.user)
        for wrong in ('', 'xx', '2026-99-99T00:00', '2026-01-01T00:00'):  # then simply all of them
            Notification.objects.update(read_at=None)
            self.client.post(reverse('contracts:read_all_messages'), {'shown_at': wrong})
            self.assertEqual(self.bell()['count'], 0, wrong)

    def test_bell_counts_all_but_lists_the_latest(self):
        for _ in range(notifications.BELL_SIZE + 3):
            self.message()
        bell = self.bell()
        self.assertEqual((len(bell['rows']), bell['count']), (notifications.BELL_SIZE, notifications.BELL_SIZE + 3))

    def test_old_and_deleted(self):
        Notification.objects.filter(pk=self.message().pk).update(created_at=timezone.now() - timedelta(days=90))
        self.message(self.contract_of(self.department, '13', deleted=True))
        self.assertEqual(self.bell()['count'], 1)
        page = self.client.get(reverse('contracts:messages'))
        self.assertEqual({key: count for key, _title, count, _icon in page.context['tabs']},
                         {'all': 2, 'unread': 1, 'sent': 0, 'failed': 2, 'waiting': 0})

    def test_sending_again_rings_the_bell_again_only_after_a_new_failure(self):
        message = self.message()
        self.tick(message)
        self.client.post(reverse('contracts:resend_notification', args=[message.pk]))
        message.refresh_from_db()
        self.assertEqual((message.status, message.read_at, message.read_by), ('pending', None, None))
        self.assertEqual(self.bell()['count'], 0)
        notifications._record_failure(message, notifications.PermanentError('x'))
        self.assertEqual(self.bell()['count'], 1)

    def test_every_message_that_is_not_sent_has_its_own_button(self):
        soon, now = timezone.now() + timedelta(minutes=5), timezone.now()
        email = self.message(channel='email', recipient='a@b.uz', status='sent', last_error='', sent_at=now)
        for fields, button in (
            ({'status': 'failed'}, True),
            ({'status': 'pending', 'next_attempt_at': soon}, True),  # the site tries again later
            ({'status': 'pending', 'last_error': '', 'next_attempt_at': now - timedelta(minutes=2)}, True),  # stuck
            ({'status': 'pending', 'last_error': '', 'next_attempt_at': now}, False),  # goes out in a moment
            ({'status': 'sending', 'last_error': ''}, False),
        ):
            sms = self.message(**fields)
            for page in (self.detail(self.contract), self.client.get(reverse('contracts:messages'))):
                with self.subTest(fields=fields, page=page.request['PATH_INFO']):
                    self.assertEqual(reverse('contracts:resend_notification', args=[sms.pk]) in page.content.decode(), button)
                    self.assertNotContains(page, reverse('contracts:resend_notification', args=[email.pk]))
                    self.assertEqual(f'id="message-{sms.pk}" data-waiting' in page.content.decode(), not button)
            if fields.get('next_attempt_at') == soon:
                self.assertContains(page, f"Sayt soat {timezone.localtime(soon):%H:%M} da")
            sms.delete()

    def test_sending_a_waiting_message_now_replaces_its_next_attempt(self):
        sms = self.message(status='pending', attempts=2, next_attempt_at=timezone.now() + timedelta(minutes=30))
        url = reverse('contracts:resend_notification', args=[sms.pk])
        with override_settings(ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p'), patch('contracts.notifications.EskizSMS') as eskiz:
            self.assertEqual(notifications.deliver_due(), (0, 0))  # its time has not come
            self.client.post(url)
            self.assertEqual(notifications.deliver_due(), (1, 0))
            with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(hours=3)):
                self.assertEqual(notifications.deliver_due(), (0, 0))
            self.client.post(url)  # an old page still shows the button
            self.assertEqual(notifications.deliver_due(), (0, 0))
        eskiz.return_value.send_sms.assert_called_once()

    def test_message_that_is_being_sent_is_not_queued_again(self):
        sms = self.message(status='sending')
        self.client.post(reverse('contracts:resend_notification', args=[sms.pk]))
        sms.refresh_from_db()
        self.assertEqual(sms.status, 'sending')

    def test_contract_page_is_calm_after_the_tick(self):
        message = self.message()
        self.assertContains(self.detail(self.contract), 'class="is-bad"')
        self.tick(message)
        page = self.detail(self.contract)
        self.assertNotContains(page, 'class="is-bad"')
        self.assertContains(page, 'Yuborilmadi')  # still true
        self.assertContains(page, 'operator, ')

    def test_history_filters(self):
        self.message(recipient='a@b.uz', channel='email', status='sent', sent_at=timezone.now())
        self.message()
        url = reverse('contracts:messages')
        found = lambda **data: self.client.get(url, data).context['page'].paginator.count
        self.assertEqual([found(), found(status='sent'), found(status='unread'), found(status='waiting'), found(status='xx')],
                         [2, 1, 1, 0, 2])
        self.assertEqual([found(q='a@b'), found(q='12'), found(q='yo‘q')], [1, 2, 0])
        today = timezone.localdate()
        self.assertEqual([found(**{'from': today}), found(to=today - timedelta(days=1))], [2, 0])

    def test_history_shows_what_was_sent(self):
        with patch('contracts.notifications.EskizSMS'):
            contract = self.create()
        page = self.client.get(reverse('contracts:messages'))
        self.assertContains(page, 'client@example.com')
        self.assertContains(page, 'Hurmatli tadbirkor')
        self.assertContains(page, reverse('contracts:detail', args=[contract.pk]))

    def test_queries_do_not_grow_with_the_list(self):
        url = reverse('contracts:messages')
        self.message()
        with self.assertNumQueries(6):
            self.client.get(url)
        for number in range(10):
            message = self.message(self.contract_of(self.department, str(20 + number)))
            self.tick(message)
        with self.assertNumQueries(6):
            self.client.get(url)
