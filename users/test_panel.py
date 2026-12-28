"""The site's own admin panel, and the limits it sets."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contracts.models import ActivityLog, ContractNew
from contracts.services import next_contract_code
from contracts.tests import Fixtures
from users.models import Department, UserProfile

GOOD = 'kamt-7xp4-hq9r'


class PanelCase(TestCase):
    def setUp(self):
        self.first = Department.objects.create(department_name='Birinchi', tin_number='1', category='1')
        self.second = Department.objects.create(department_name='Ikkinchi', tin_number='2', category='2')
        self.admin = self.person('admin', role='superadmin')
        self.clerk = self.person('operator', department=self.first)
        self.client.force_login(self.admin)

    def person(self, username, role='moder', department=None, superuser=False):
        create = User.objects.create_superuser if superuser else User.objects.create_user
        user = create(username, password='eski-parol-1')
        UserProfile.objects.create(user=user, role=role, department=department)
        return user

    def form(self, **changes):
        return {'username': 'operator', 'first_name': 'Lola', 'last_name': '', 'email': '', 'phone': '+998901234567',
                'role': 'moder', 'scope': 'all', **changes}

    def save(self, user, **changes):
        response = self.client.post(reverse('panel:edit_user', args=[user.pk]), self.form(**{'username': user.username, **changes}))
        user.refresh_from_db()
        user.userprofile.refresh_from_db()
        return response

    def contract(self, department, code, **fields):
        return ContractNew.objects.create(partner=department, code=str(code), author=self.clerk, **fields)


class AccessTests(PanelCase):
    def urls(self):
        for name, args in (('users', []), ('create_user', []), ('edit_user', [self.clerk.pk]), ('set_password', [self.clerk.pk]),
                           ('set_active', [self.clerk.pk]), ('companies', []), ('contract_number', [self.first.pk])):
            yield reverse(f'panel:{name}', args=args)

    def test_only_administrators_get_in(self):
        for role in ('moder', 'regionaladmin'):
            self.client.force_login(self.person(role, role=role))
            for url in self.urls():
                self.assertEqual(self.client.post(url, {'active': '0', 'password': GOOD, 'number': '9'}).status_code, 403, url)
        self.client.logout()
        for url in self.urls():
            self.assertIn('/users/login', self.client.post(url).url)
        self.clerk.refresh_from_db()
        self.assertTrue(self.clerk.is_active)
        self.assertTrue(self.clerk.check_password('eski-parol-1'))

    def test_the_admin_of_django_is_gone(self):
        self.client.force_login(self.person('root', superuser=True))
        self.assertContains(self.client.get('/admin-panel/'), 'Boshqaruv paneli')
        for path in ('login/', 'auth/user/', 'contracts/contractnew/'):
            self.assertEqual(self.client.get(f'/admin-panel/{path}').status_code, 404, path)

    def test_only_a_superuser_changes_a_superuser(self):
        root = self.person('root', superuser=True)
        for name in ('edit_user', 'set_password', 'set_active'):
            response = self.client.post(reverse(f'panel:{name}', args=[root.pk]), self.form(password=GOOD, active='0'))
            self.assertEqual(response.status_code, 403, name)
        self.assertNotContains(self.client.get(reverse('panel:users')), reverse('panel:edit_user', args=[root.pk]))
        root.refresh_from_db()
        self.assertTrue(root.is_active and root.check_password('eski-parol-1'))

    def test_administrators_cannot_lock_themselves_out(self):
        self.assertEqual(self.client.post(reverse('panel:set_active', args=[self.admin.pk]), {'active': '0'}).status_code, 403)
        self.client.post(reverse('panel:set_password', args=[self.admin.pk]), {'password': GOOD})
        self.save(self.admin, role='moder', scope='some', departments=[self.first.pk], first_name='Anvar')
        self.assertEqual((self.admin.first_name, self.admin.userprofile.role), ('Anvar', 'superadmin'))
        self.assertFalse(self.admin.userprofile.departments.exists())
        self.assertTrue(self.admin.is_active and self.admin.check_password('eski-parol-1'))


class StaffTests(PanelCase):
    def test_new_user_can_sign_in_with_the_password_shown_once(self):
        url = reverse('panel:create_user')
        response = self.client.post(url, self.form(username='yangi', password=GOOD, scope='some', departments=[self.second.pk]))
        self.assertContains(response, GOOD)
        self.assertIn('no-store', response.headers['Cache-Control'])
        user = User.objects.get(username='yangi')
        self.assertNotContains(self.client.get(reverse('panel:edit_user', args=[user.pk])), GOOD)
        self.assertEqual((user.userprofile.phone, user.userprofile.department), ('+998901234567', self.second))
        self.assertFalse(user.is_staff or user.is_superuser)
        self.client.logout()
        self.client.post(reverse('users:login'), {'username': 'yangi', 'password': GOOD})
        self.assertContains(self.client.get(reverse('users:index')), 'Ikkinchi')

    def test_mistakes_are_explained_and_save_nothing(self):
        url = reverse('panel:create_user')
        for changes, text in (
            ({'username': 'OPERATOR'}, 'Bu login band'), ({'username': 'a b'}, 'belgilari mumkin'),
            ({'password': '12345'}, 'kamida 8 ta'), ({'password': '4838291047'}, "harf ham bo"),
            ({'password': 'yangiodam1'}, "o&#x27;xshash"), ({'password': ''}, "Bu maydonni to"),
            ({'scope': 'some'}, 'Kamida bitta tashkilotni'), ({'role': ''}, "Bu maydonni to"),
        ):
            data = self.form(**{'username': 'yangiodam', 'password': GOOD, **changes})
            self.assertContains(self.client.post(url, data), text, msg_prefix=str(changes))
        self.assertEqual(User.objects.count(), 2)

    def test_new_password_signs_the_person_out(self):
        other = self.client_class()
        other.force_login(self.clerk)
        url = reverse('panel:set_password', args=[self.clerk.pk])
        self.assertContains(self.client.post(url, {'password': 'operator'}), "juda o&#x27;xshash")
        self.assertEqual(other.get(reverse('users:index')).status_code, 200)
        response = self.client.post(url, {'password': GOOD})
        self.assertContains(response, GOOD)
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertIn('/users/login', other.get(reverse('users:index')).url)
        self.assertTrue(other.login(username='operator', password=GOOD))

    def test_blocked_person_is_out_at_once_and_can_come_back(self):
        other = self.client_class()
        other.force_login(self.clerk)
        url = reverse('panel:set_active', args=[self.clerk.pk])
        self.client.post(url, {'active': '0'})
        self.assertIn('/users/login', other.get(reverse('users:index')).url)
        self.assertFalse(other.login(username='operator', password='eski-parol-1'))
        self.client.post(url, {'active': '1'})
        self.assertTrue(other.login(username='operator', password='eski-parol-1'))
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_list_filters(self):
        self.save(self.clerk, scope='some', departments=[self.first.pk])
        User.objects.create_user('eski', is_active=False)  # an old account without a profile
        def names(**params):
            return sorted(person.username for person in self.client.get(reverse('panel:users'), params).context['page'])
        self.assertEqual(names(), ['admin', 'eski', 'operator'])
        self.assertEqual(names(status='blocked'), ['eski'])
        self.assertEqual(names(q='lola 90'), ['operator'])
        self.assertEqual(names(department=self.first.pk), ['admin', 'operator'])
        self.assertEqual(names(department=self.second.pk), ['admin'])
        self.assertEqual(names(department='x'), ['admin', 'eski', 'operator'])

    def test_account_without_a_profile_gets_one(self):
        user = User.objects.create_user('eski')
        self.assertEqual(self.client.get(reverse('panel:edit_user', args=[user.pk])).status_code, 200)
        self.client.post(reverse('panel:edit_user', args=[user.pk]), self.form(username='eski', role='regionaladmin'))
        self.assertEqual(UserProfile.objects.get(user=user).role, 'regionaladmin')

    def test_companies_show_their_people(self):
        self.save(self.clerk, scope='some', departments=[self.first.pk])
        page = self.client.get(reverse('panel:companies'))
        people = {d.department_name: [user.username for user in d.people] for d in page.context['departments']}
        self.assertEqual(people, {'Birinchi': ['operator'], 'Ikkinchi': []})
        self.assertEqual(page.context['everywhere'], 1)


class LogTests(PanelCase):
    """What an administrator does here is in the activity log (contracts/activity.py)."""

    def log(self):
        found = [(row.author, row.label, row.changes) for row in ActivityLog.objects.order_by('pk')]
        ActivityLog.objects.all().delete()
        return found

    def test_changes_of_a_person(self):
        self.save(self.clerk)
        self.log()
        self.save(self.clerk)
        self.assertEqual(self.log(), [])
        self.save(self.clerk, role='regionaladmin', scope='some', departments=[self.first.pk, self.second.pk])
        self.assertEqual(self.log(), [(self.admin, 'operator', [
            ['role', 'moder', 'regionaladmin'], ['departments', 'all', 'Birinchi, Ikkinchi']])])
        page = self.save_and_read_log(scope='all', role='regionaladmin')
        self.assertContains(page, 'Barcha tashkilotlar</ins>')
        self.assertContains(page, reverse('panel:edit_user', args=[self.clerk.pk]))
        self.log()
        self.client.post(reverse('panel:set_active', args=[self.clerk.pk]), {'active': '0'})
        self.assertEqual(self.log(), [(self.admin, 'operator', [['is_active', True, False]])])

    def save_and_read_log(self, **changes):
        self.save(self.clerk, **changes)
        return self.client.get(reverse('users:activity'), {'user': self.admin.pk})

    def test_next_number(self):
        self.log()
        self.client.post(reverse('panel:contract_number', args=[self.first.pk]), {'number': '50'})
        self.assertEqual(self.log(), [(self.admin, 'Birinchi', [['next_number', None, 50]])])

    def test_the_log_is_a_page_of_the_panel(self):
        for page in ('panel:users', 'users:activity'):
            self.assertContains(self.client.get(reverse(page)), f'href="{reverse("users:activity")}"')
        self.assertContains(self.client.get(reverse('panel:edit_user', args=[self.clerk.pk])),
                            f'{reverse("users:activity")}?user={self.clerk.pk}')


class EmptySiteTests(TestCase):
    def test_first_administrator_adds_the_first_organisation(self):
        self.client.force_login(User.objects.create_superuser('root', password='x'))
        create = reverse('users:create_department')
        self.assertContains(self.client.get(reverse('users:index'), follow=True), create)
        self.assertEqual(self.client.get(create).status_code, 200)
        self.client.post(reverse('users:save_department'), {'tin_number': '300000000', 'department': 'Bir', 'category': '1'})
        self.client.post(reverse('users:choose_department'), {'department': Department.objects.get().pk})
        self.assertContains(self.client.get(reverse('users:index')), 'Bir')


class LimitTests(PanelCase):
    """A person limited to some organisations sees nothing of the others."""

    def setUp(self):
        super().setUp()
        self.own, self.foreign = self.contract(self.first, 1), self.contract(self.second, 77)

    def limit(self, *departments):
        self.save(self.clerk, scope='some', departments=[d.pk for d in departments])
        self.client.force_login(self.clerk)

    def test_without_a_limit_everything_works_as_before(self):
        self.client.force_login(self.clerk)
        self.assertEqual(self.client.get(reverse('contracts:detail', args=[self.foreign.pk])).status_code, 200)
        self.client.post(reverse('users:choose_department'), {'department': self.second.pk})
        self.assertEqual(UserProfile.objects.get(user=self.clerk).department, self.second)

    def test_contracts_of_other_organisations_are_not_found(self):
        self.limit(self.first)
        self.assertEqual(self.client.get(reverse('contracts:detail', args=[self.own.pk])).status_code, 200)
        for name in ('detail', 'context', 'edit_contract_company', 'edit_contract_person', 'public_contract', 'add_additional'):
            self.assertEqual(self.client.get(reverse(f'contracts:{name}', args=[self.foreign.pk])).status_code, 404, name)
        for name in ('close', 'cancel', 'delete', 'save_additional', 'preview_context'):
            self.assertEqual(self.client.post(reverse(f'contracts:{name}', args=[self.foreign.pk])).status_code, 404, name)
        note = self.foreign.notifications.create(channel='sms', recipient='1', body='x', status='failed')
        self.assertEqual(self.client.post(reverse('contracts:resend_notification', args=[note.pk])).status_code, 404)
        self.foreign.refresh_from_db()
        self.assertFalse(self.foreign.deleted or self.foreign.done_deal or self.foreign.canceled or self.foreign.is_public)
        page = self.client.get(reverse('contracts:create_contract_company'), {'copy': self.foreign.pk})
        self.assertNotIn('copied_from', page.context)

    def test_other_organisations_cannot_be_chosen_or_changed(self):
        self.limit(self.first)
        page = self.client.get(reverse('users:choose_department'))
        self.assertEqual(list(page.context['departments']), [self.first])
        self.assertEqual(self.client.post(reverse('users:choose_department'), {'department': self.second.pk}).status_code, 404)
        self.assertNotContains(self.client.get(reverse('users:departments')), 'Ikkinchi')
        self.assertEqual(self.client.get(reverse('users:edit_department', args=[self.second.pk])).status_code, 404)
        save = lambda **data: self.client.post(reverse('users:save_department'), {
            'department': 'X', 'category': '1', **data}).status_code
        self.assertEqual(save(department_id=self.second.pk, tin_number='2'), 404)
        self.assertEqual(save(tin_number='2'), 403)  # an existing INN without the id would have changed that organisation
        self.assertEqual(self.client.get(reverse('users:create_department')).status_code, 403)
        self.second.refresh_from_db()
        self.assertEqual(self.second.department_name, 'Ikkinchi')
        self.assertEqual(save(department_id=self.first.pk, tin_number='1'), 302)

    def test_home_page_counts_only_the_allowed_ones(self):
        self.limit(self.first)
        page = self.client.get(reverse('users:index'), {'scope': 'all'})
        self.assertEqual(page.context['totals']['count'], 1)
        self.client.force_login(self.admin)
        UserProfile.objects.filter(user=self.admin).update(department=self.first)
        self.assertEqual(self.client.get(reverse('users:index'), {'scope': 'all'}).context['totals']['count'], 2)

    def test_the_chosen_organisation_follows_the_limit(self):
        chosen = lambda: UserProfile.objects.get(user=self.clerk).department
        self.limit(self.first, self.second)
        self.assertEqual(chosen(), self.first)
        self.client.force_login(self.admin)
        self.limit(self.second)
        self.assertEqual(chosen(), self.second)
        self.client.force_login(self.admin)
        third = Department.objects.create(department_name='Uchinchi', tin_number='3', category='1')
        self.limit(self.first, third)
        self.assertIsNone(chosen())
        self.assertRedirects(self.client.get(reverse('contracts:index')), reverse('users:choose_department'))

    def test_a_superadmin_is_never_limited(self):
        self.save(self.clerk, role='superadmin', scope='some', departments=[self.first.pk])
        self.assertIsNone(self.clerk.userprofile.department_ids())
        self.assertFalse(self.clerk.userprofile.departments.exists())


class NextNumberTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        UserProfile.objects.update(role='superadmin')
        self.url = reverse('panel:contract_number', args=[self.department.pk])

    def set(self, number):
        return self.client.post(self.url, {'number': number})

    def test_number_of_a_deleted_test_contract_is_used_again(self):
        self.create()
        test = self.create()
        self.assertEqual(test.code, '2')
        self.assertContains(self.set('2'), '2-shartnoma bor')
        self.client.post(reverse('contracts:delete', args=[test.pk]))
        self.assertContains(self.client.get(self.url), 'value="3"')
        self.assertEqual(self.set('2').status_code, 302)
        self.assertContains(self.client.get(reverse('panel:companies')), '<b>2</b>')
        self.assertEqual([self.create().code for _ in range(2)], ['2', '3'])

    def test_a_higher_number_is_used_once_and_then_continued(self):
        self.set('128')
        self.assertEqual([self.create().code for _ in range(2)], ['128', '129'])
        self.department.refresh_from_db()
        self.assertEqual((self.department.next_number, self.department.next_number_year), (None, None))

    def test_a_number_set_for_last_year_is_not_used(self):
        year = timezone.localdate().year
        self.set('128')
        self.assertEqual(next_contract_code(self.department, year + 1), '1')
        self.department.refresh_from_db()
        self.assertIsNone(self.department.next_number)

    def test_other_organisations_keep_their_numbers(self):
        other = Department.objects.create(department_name='Boshqa', tin_number='9', category='1')
        self.set('50')
        self.assertEqual(next_contract_code(other, timezone.localdate().year), '1')
