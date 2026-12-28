import io
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from users.models import Client_company, Client_Person, Department, UserProfile


class UsersTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(tin_number='1', department_name='D', category='1')
        self.user = User.objects.create_user('operator', password='old')
        UserProfile.objects.create(user=self.user, role='moder', department=self.department)
        self.client.force_login(self.user)

    def test_lookups_and_user_creation_need_permission(self):
        self.assertEqual(self.client.get(reverse('users:create_user')).status_code, 403)
        self.client.logout()
        for name in ('fetch_company', 'bank_by_mfo', 'check_company', 'check_person', 'create_user'):
            response = self.client.get(reverse(f'users:{name}'))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn('/users/login', response.url)

    def test_superuser_creates_user_with_profile(self):
        self.client.force_login(User.objects.create_superuser('root', password='x'))
        self.assertEqual(self.client.get(reverse('users:create_user')).status_code, 200)
        self.client.post(reverse('users:create_user'), {
            'username': 'new', 'email': '', 'password': 'pw', 'role': 'moder', 'department': self.department.pk})
        self.assertEqual(UserProfile.objects.get(user__username='new').department, self.department)

    def test_check_company_finds_yatt_by_pinfl(self):
        Client_company.objects.create(tin_number='5', pinfl_number_if_yatt='12345678901234')
        response = self.client.get(reverse('users:check_company'), {'pinfl': '12345678901234'})
        self.assertTrue(response.json()['exists'])
        self.assertEqual(self.client.get(reverse('users:check_company')).status_code, 400)

    @override_settings(SOLIQ_API_KEY='k')
    def test_fetch_company_errors_are_answers_not_crashes(self):
        url = reverse('users:fetch_company')
        self.assertEqual(self.client.get(url, {'pinfl': '12345678901234'}).status_code, 400)
        with patch('users.soliq.requests.get', side_effect=requests.Timeout), self.assertLogs('users.soliq'):
            self.assertEqual(self.client.get(url, {'tin': '123456789'}).status_code, 502)

    def test_save_pages_opened_directly_redirect(self):
        for name in ('save_client_person', 'save_client_company', 'save_department', 'save_password'):
            self.assertEqual(self.client.get(reverse(f'users:{name}')).status_code, 302, name)

    def test_two_persons_without_inn(self):
        for pinfl in ('1', '2'):
            self.client.post(reverse('users:save_client_person'), {'pinfl': pinfl, 'tin_number': ''})
        self.assertEqual(Client_Person.objects.filter(tin_number=None).count(), 2)

    def test_password_change_keeps_user_logged_in(self):
        self.client.post(reverse('users:save_password'), {
            'id': self.user.pk, 'password': 'old', 'newpassword': 'new', 'renewpassword': 'new'})
        self.assertEqual(self.client.get(reverse('users:user_profile')).status_code, 200)


class PagesTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(
            department_name='Bir', tin_number='300000000', category='1', email='a@gmail.com', app_password='maxfiy')
        self.user = User.objects.create_user('operator', password='pass')
        self.profile = UserProfile.objects.create(user=self.user, role='moder', department=self.department)
        self.client.force_login(self.user)

    def test_menu_is_short_and_marks_the_open_page(self):
        def menu(name):
            html = self.client.get(reverse(name)).content.decode()
            return html[html.index('<nav class="sidebar"'):].split('</nav>')[0]
        links = ('users:index', 'contracts:index', 'sms_gate:index', 'users:client_company', 'users:client_person',
                 'products:index', 'users:departments')
        for name in links + ('users:create_client_company', 'products:create'):
            html = menu(name)
            self.assertEqual(html.count('class="side-link"'), len(links))
            self.assertEqual(html.count('aria-current="page"'), 1, name)
            for link in links:
                self.assertIn(f'href="{reverse(link)}"', html)

    def test_administrator_pages_are_only_in_the_menu_of_administrators(self):
        links = [f'href="{reverse(name)}"' for name in ('users:create_user', 'admin:index')]
        for allowed in (False, True):
            page = self.client.get(reverse('users:index'))
            for link in links:
                (self.assertContains if allowed else self.assertNotContains)(page, link)
            User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)

    def test_sign_in_page_works_without_the_lorry(self):
        self.client.logout()
        url = reverse('users:login')
        self.assertContains(self.client.get(url), 'data-lorry="drives"')
        self.assertContains(self.client.post(url, {'username': 'operator', 'password': 'xato'}), 'data-lorry="waits"')
        self.assertEqual(self.client.post(url, {'username': 'operator', 'password': 'pass'}).status_code, 302)

    def test_client_search_filter_and_export(self):
        Client_company.objects.create(client_name='Alfa Savdo', tin_number='111111111', verified=True)
        Client_company.objects.create(client_name='Beta', pinfl_number_if_yatt='12345678901234')
        url = reverse('users:client_company')
        names = lambda **params: [c.client_name for c in self.client.get(url, params).context['page']]
        self.assertEqual(names(), ['Beta', 'Alfa Savdo'])
        self.assertEqual(names(q='savdo'), ['Alfa Savdo'])
        self.assertEqual(names(tin_number='1111'), ['Alfa Savdo'])
        self.assertEqual(names(verified_status='false'), ['Beta'])
        self.assertEqual(self.client.get(url, {'export': 'xlsx'}).content[:2], b'PK')

    def test_client_picker_separates_company_and_yatt(self):
        Client_company.objects.create(client_name='Savdo A', tin_number='111111111')
        Client_company.objects.create(client_name='Savdo B', pinfl_number_if_yatt='12345678901234')
        Client_Person.objects.create(client_name='Savdo C', pinfl='22345678901234')
        url = reverse('users:client_options')
        names = lambda kind: [row['name'] for row in self.client.get(url, {'kind': kind, 'q': 'savdo'}).json()['results']]
        self.assertEqual([names(kind) for kind in ('company', 'yatt', 'person', 'any')],
                         [['Savdo A'], ['Savdo B'], ['Savdo C'], ['Savdo A', 'Savdo B']])

    def test_taken_number_is_explained(self):
        Client_company.objects.create(client_name='Bir', tin_number='111111111')
        second = Client_company.objects.create(client_name='Ikki', tin_number='222222222')
        response = self.client.post(reverse('users:save_client_company'), {
            'client_id': second.pk, 'tin_number': '111111111', 'client_name': 'Ikki'}, follow=True)
        self.assertContains(response, 'boshqa mijozga tegishli')
        second.refresh_from_db()
        self.assertEqual(second.tin_number, '222222222')

    def save_department(self, **changes):
        self.client.post(reverse('users:save_department'), {
            'department_id': self.department.pk, 'tin_number': '300000000', 'department': 'Bir', 'category': '1',
            'email': 'yangi@gmail.com', 'app_password': '', **changes})
        self.department.refresh_from_db()
        return self.department.email, self.department.app_password

    def test_mail_settings_are_for_the_administrator(self):
        page = reverse('users:edit_department', args=[self.department.pk])
        self.assertNotContains(self.client.get(page), 'app_password')
        self.assertEqual(self.save_department(app_password='x'), ('a@gmail.com', 'maxfiy'))

        self.profile.role = 'superadmin'
        self.profile.save()
        response = self.client.get(page)
        self.assertContains(response, 'app_password')
        self.assertNotContains(response, 'maxfiy')  # the saved password never reaches the browser
        self.assertEqual(self.save_department(), ('yangi@gmail.com', 'maxfiy'))
        self.assertEqual(self.save_department(app_password='abcd efgh ijkl mnop'), ('yangi@gmail.com', 'abcdefghijklmnop'))

    def test_new_superuser_can_start(self):
        self.client.force_login(User.objects.create_superuser('boss', password='pass'))
        self.assertRedirects(self.client.get(reverse('users:index')), reverse('users:choose_department'))
        response = self.client.post(reverse('users:choose_department'), {'department': self.department.pk}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse('users:create_user')).status_code, 200)

    def test_wrong_password_keeps_the_login(self):
        self.client.logout()
        response = self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'xato'})
        self.assertContains(response, 'value="operator"')

    def test_error_pages_are_in_uzbek(self):
        self.assertContains(self.client.get('/yoq-sahifa/'), 'Sahifa topilmadi', status_code=404)
        self.assertContains(self.client.get(reverse('users:create_user')), "Ruxsat yo'q", status_code=403)
        self.assertIn('Serverda xatolik', render_to_string('500.html'))

    def test_front_end_files_work_before_collectstatic(self):
        response = self.client.get('/static/roadstar/css/app.css')
        self.assertEqual((response.status_code, response['Content-Type']), (200, 'text/css'))
        self.assertEqual(self.client.get('/static/roadstar/%2e%2e/%2e%2e/manage.py').status_code, 400)


COMPANY = {
    'company': {'name': '"TEST  SAVDO" MCHJ', 'streetName': 'Eski manzil'},
    'companyBillingAddress': {
        'region': {'name_uz_latn': 'Buxoro viloyati'}, 'district': {'name_uz_latn': 'Kogon tumani'},
        'streetName': "Mustaqillik ko'chasi, 1",
    },
    'companyContact': {'phone': None, 'email': 'Info@Test.UZ'},
    'directorContact': {'phone': '(90) 123-45-67', 'email': 'director@test.uz'},
    'director': {'lastName': 'ALIYEV', 'firstName': 'VALI', 'middleName': None},
}
YATT = {
    'tin': 512345678, 'phoneNumber': '998901234567', 'formName': {'uz': 'Yakka tartibdagi tadbirkor'},
    'entrepreneurshipDirector': {'lastName': 'KARIMOV', 'firstName': 'ANVAR', 'middleName': 'OLIMOVICH'},
    'entrepreneurshipAddress': {'address': 'Navoiy MFY, 5'},
}


def answer(data, status=200):
    json = Mock(side_effect=ValueError) if data is None else Mock(return_value=data)
    return patch('users.soliq.requests.get', return_value=Mock(status_code=status, json=json))


@override_settings(SOLIQ_API_KEY='k')
class SoliqLookupTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('operator'))

    def fetch(self, **params):
        return self.client.get(reverse('users:fetch_company'), params)

    def test_company_fields(self):
        with answer(COMPANY) as get:
            response = self.fetch(tin='123456789')
        self.assertEqual(response.json(), {
            'tin_number': '123456789',
            'client_name': '"TEST SAVDO" MCHJ',
            'address': "Buxoro viloyati, Kogon tumani, Mustaqillik ko'chasi, 1",
            'phone_number': '+998901234567',
            'email': 'info@test.uz',
            'head_of_company': 'ALIYEV VALI',
        })
        self.assertTrue(get.call_args.args[0].endswith('/company/info/123456789'))
        self.assertEqual(get.call_args.kwargs['headers']['X-API-KEY'], 'k')

    def test_company_with_gaps_in_the_answer(self):
        with answer({'company': {'name': 'A', 'streetName': 'Eski manzil'}, 'companyBillingAddress': None}):
            fields = self.fetch(tin='123456789').json()
        self.assertEqual((fields['address'], fields['phone_number'], fields['email']), ('Eski manzil', '', ''))

    def test_yatt_fields(self):
        with answer(YATT) as get:
            fields = self.fetch(pinfl='12345678901234', passport_series='aa1234567').json()
        self.assertEqual(get.call_args.kwargs['params'], {'passportSeries': 'AA', 'passportNumber': '1234567'})
        self.assertEqual(fields['client_name'], '"KARIMOV ANVAR OLIMOVICH" Yakka tartibdagi tadbirkor')
        self.assertEqual(fields['person_name'], 'KARIMOV ANVAR OLIMOVICH')
        self.assertEqual((fields['tin_number'], fields['address']), ('512345678', 'Navoiy MFY, 5'))
        self.assertEqual(fields['passport_series'], 'AA1234567')

    def test_not_found_is_404(self):
        for data, status in (({}, 200), ({'company': None}, 200), ({'message': 'x'}, 404), (None, 404)):
            with answer(data, status):
                self.assertEqual(self.fetch(tin='123456789').status_code, 404, (data, status))

    def test_refused_key_and_bad_answers_are_502_and_logged(self):
        for data, status in (({}, 401), (None, 403), (None, 200), ([], 200), ({}, 500)):
            with answer(data, status), self.assertLogs('users.soliq', 'ERROR'):
                self.assertEqual(self.fetch(tin='123456789').status_code, 502, (data, status))

    def test_personal_numbers_stay_out_of_the_log(self):
        error = requests.ConnectionError('url: /entrepreneur/info/12345678901234?passportNumber=1234567')
        with patch('users.soliq.requests.get', side_effect=error), self.assertLogs('users.soliq') as logs:
            self.fetch(pinfl='12345678901234', passport_series='AA1234567')
        self.assertNotIn('1234567', ''.join(logs.output))

    def test_phone_formats(self):
        for raw, expected in (
            ('+998 90 123 45 67', '+998901234567'), ('901234567; 911111111', '+998901234567'),
            (998901234567, '+998901234567'), ('12-34', '12-34'), (None, ''),
        ):
            with answer({'company': {'name': 'A'}, 'companyContact': {'phone': raw}}):
                self.assertEqual(self.fetch(tin='123456789').json()['phone_number'], expected)

    def test_bank_comes_from_the_most_used_saved_name(self):
        for n, bank in enumerate(('Xato', 'Ipak Yuli', 'Ipak Yuli', '', None)):
            Client_company.objects.create(tin_number=str(n), mfo='00444', bank_address=bank)
        Department.objects.create(tin_number='9', category='1', mfo='00111', bank_address='NBU')
        for mfo, bank in (('00444', 'Ipak Yuli'), ('00111', 'NBU'), ('99999', ''), ('', '')):
            response = self.client.get(reverse('users:bank_by_mfo'), {'mfo': mfo})
            self.assertEqual(response.json(), {'bank_address': bank}, mfo)

    def test_field_list_hides_the_values(self):
        out = io.StringIO()
        with answer(COMPANY):
            call_command('soliq_fields', '123456789', stdout=out)
        self.assertIn('company.name: str', out.getvalue())
        self.assertIn('companyContact.phone: empty', out.getvalue())
        self.assertNotIn('TEST', out.getvalue())
