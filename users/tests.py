import io
from contextlib import contextmanager
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.management.base import CommandError
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse

from users.models import Client_company, Client_Person, Department, DidoxSettings, UserProfile


class UsersTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(tin_number='1', department_name='D', category='1')
        self.user = User.objects.create_user('operator', password='old')
        UserProfile.objects.create(user=self.user, role='moder', department=self.department)
        self.client.force_login(self.user)

    def test_lookups_need_a_login(self):
        self.client.logout()
        for name in ('fetch_company', 'bank_by_mfo', 'check_company', 'check_person'):
            response = self.client.get(reverse(f'users:{name}'))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn('/users/login', response.url)

    def test_check_company_finds_yatt_by_pinfl(self):
        Client_company.objects.create(tin_number='5', pinfl_number_if_yatt='12345678901234')
        response = self.client.get(reverse('users:check_company'), {'pinfl': '12345678901234'})
        self.assertTrue(response.json()['exists'])
        self.assertEqual(self.client.get(reverse('users:check_company')).status_code, 400)

    @override_settings(SOLIQ_API_KEY='k')
    def test_fetch_company_errors_are_answers_not_crashes(self):
        url = reverse('users:fetch_company')
        self.assertEqual(self.client.get(url, {'pinfl': '123'}).status_code, 400)
        response = self.client.get(url, {'pinfl': '12345678901234'})
        self.assertEqual((response.status_code, response.json()['need_passport']), (400, True))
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
            'id': self.user.pk, 'password': 'old', 'newpassword': 'yangi-parol-8', 'renewpassword': 'yangi-parol-8'})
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

    def test_the_admin_panel_is_only_in_the_menu_of_administrators(self):
        link = f'href="{reverse("panel:users")}"'
        self.assertNotContains(self.client.get(reverse('users:index')), link)
        UserProfile.objects.update(role='superadmin')
        self.assertContains(self.client.get(reverse('users:index')), link)
        UserProfile.objects.update(role='moder')
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.assertContains(self.client.get(reverse('users:index')), link)

    def test_every_month_on_the_home_page_has_its_own_tower(self):
        page = self.client.get(reverse('users:index'))
        self.assertEqual(len({month['look'] for month in page.context['monthly']}), 6)
        self.assertContains(page, 'data-look="', count=6)
        self.assertContains(page, 'data-chart="', count=2)  # the city and the line graph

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

    def test_every_kind_of_client_has_its_own_icon(self):
        Client_company.objects.create(client_name='Savdo A', tin_number='111111111')
        Client_company.objects.create(client_name='Savdo B', pinfl_number_if_yatt='12345678901234')
        Client_Person.objects.create(client_name='Savdo C', pinfl='22345678901234')
        page = self.client.get(reverse('users:client_company'))
        self.assertContains(page, 'class="kind kind-company"', 1)
        self.assertContains(page, 'class="kind kind-yatt"', 1)
        self.assertContains(self.client.get(reverse('users:client_person')), 'class="kind kind-person"', 1)
        found = self.client.get(reverse('users:global_search'), {'q': 'savdo'}).json()['results']
        self.assertEqual([(row['title'], row['icon']) for row in found],
                         [('Savdo A', 'building'), ('Savdo B', 'shop'), ('Savdo C', 'person')])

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

    @override_settings(EMAIL_HOST_USER='site@roadstar.uz', EMAIL_HOST_PASSWORD='p')
    def test_organisation_goes_back_to_the_site_mailbox(self):
        self.profile.role = 'superadmin'
        self.profile.save()
        form, table = reverse('users:edit_department', args=[self.department.pk]), reverse('users:departments')
        self.assertContains(self.client.get(form), 'site@roadstar.uz')
        self.assertContains(self.client.get(table), "O'z Gmaili")
        self.assertEqual(self.save_department(email='', app_password='x'), (None, None))
        self.assertContains(self.client.get(table), 'Sayt pochtasi')
        with override_settings(EMAIL_HOST_PASSWORD=''):
            self.assertContains(self.client.get(table), 'Sozlanmagan')
            self.assertNotContains(self.client.get(form), 'site@roadstar.uz')

    def test_new_superuser_can_start(self):
        self.client.force_login(User.objects.create_superuser('boss', password='pass'))
        self.assertRedirects(self.client.get(reverse('users:index')), reverse('users:choose_department'))
        response = self.client.post(reverse('users:choose_department'), {'department': self.department.pk}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(reverse('panel:users')).status_code, 200)

    def test_wrong_password_keeps_the_login(self):
        self.client.logout()
        response = self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'xato'})
        self.assertContains(response, 'value="operator"')

    def test_error_pages_are_in_uzbek(self):
        self.assertContains(self.client.get('/yoq-sahifa/'), 'Sahifa topilmadi', status_code=404)
        self.assertContains(self.client.get(reverse('panel:users')), "Ruxsat yo'q", status_code=403)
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
# The shape of a live soliq.uz answer from 2026-12-28, with invented values.
LIVE_COMPANY = {
    'company': {
        'tin': '123456789', 'name': '"TEST SAVDO" MAS\'ULIYATI CHEKLANGAN JAMIYAT', 'shortName': '"TEST SAVDO" MCHJ',
        'status': 0, 'liquidationDate': None, 'vatNumber': 300000000000,
        'statusDetail': {'code': '0', 'name_uz_latn': 'Faoliyat körsatayotgan', 'group': 'ACTIVE'},
        'region': None, 'district': None, 'villageCode': 1, 'villageName': 'ZARAFSHON',
        'streetName': 'NAVOIY', 'flat': None, 'house': None,
    },
    'companyBillingAddress': {
        'countryCode': 860, 'region': {'code': 1706, 'name_uz_latn': 'Buxoro viloyati'},
        'district': {'code': 1706246, 'name_uz_latn': 'Jondor tumani'},
        'village': None, 'streetName': 'NAVOIY', 'house': None, 'flat': None, 'postcode': '200100',
    },
    'director': {'lastName': 'ALIYEV', 'firstName': 'VALI', 'middleName': 'OLIMOVICH'},
    'accountant': {'lastName': 'KARIMOV', 'firstName': 'ANVAR', 'middleName': 'OLIMOVICH'},
}


def answer(data, status=200):
    json = Mock(side_effect=ValueError) if data is None else Mock(return_value=data)
    return patch('users.soliq.requests.get', return_value=Mock(status_code=status, json=json))


class OrganisationPicturesTests(TestCase):
    def setUp(self):
        self.salon = Department.objects.create(department_name='Salon', tin_number='300000001', category='1')
        self.parts = Department.objects.create(department_name='Qismlar', tin_number='300000002', category='2')
        user = User.objects.create_user('operator')
        UserProfile.objects.create(user=user, role='moder', department=self.parts)
        self.client.force_login(user)

    def test_street_has_a_building_for_every_organisation(self):
        page = self.client.get(reverse('users:departments'))
        self.assertContains(page, 'data-plot=', count=2)
        self.assertContains(page, f'data-plot="{self.parts.pk}" data-home')  # the lorry waits there
        self.assertContains(page, ' data-home', count=1)
        self.assertContains(page, 'class="thing thing-salon"', count=2)  # in the street and in the table
        self.assertContains(page, 'class="thing thing-parts-shop"', count=2)
        UserProfile.objects.update(department=None)  # a profile goes together with its organisation
        Department.objects.all().delete()
        self.assertNotContains(self.client.get(reverse('users:departments')), 'data-street')

    def test_building_beside_the_form_and_on_the_choice_page(self):
        page = self.client.get(reverse('users:edit_department', args=[self.parts.pk]))
        self.assertContains(page, 'data-building="parts-shop"')
        self.assertContains(self.client.get(reverse('users:create_department')), 'data-building="salon"')
        self.assertContains(self.client.get(reverse('users:choose_department')), 'thing-parts-shop', count=1)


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
            'warning': '', 'bank_address': '', 'source': 'soliq.uz',
        })
        self.assertTrue(get.call_args.args[0].endswith('/company/info/123456789'))
        self.assertEqual(get.call_args.kwargs['headers']['X-API-KEY'], 'k')

    def test_live_answer(self):
        with answer(LIVE_COMPANY):
            fields = self.fetch(tin='123456789').json()
        self.assertEqual(fields, {
            'tin_number': '123456789',
            'client_name': '"TEST SAVDO" MAS\'ULIYATI CHEKLANGAN JAMIYAT',
            'address': 'Buxoro viloyati, Jondor tumani, ZARAFSHON, NAVOIY',
            'phone_number': '', 'email': '',
            'head_of_company': 'ALIYEV VALI OLIMOVICH',
            'warning': '', 'bank_address': '', 'source': 'soliq.uz',
        })

    def test_house_and_flat_are_part_of_the_address(self):
        billing = {**LIVE_COMPANY['companyBillingAddress'], 'house': 12, 'flat': '3A'}
        with answer({**LIVE_COMPANY, 'companyBillingAddress': billing}):
            address = self.fetch(tin='123456789').json()['address']
        self.assertTrue(address.endswith('NAVOIY, 12-uy, 3A'), address)

    def test_address_in_the_usual_alphabet_without_a_second_mahalla(self):
        company = {**LIVE_COMPANY['company'], 'villageName': 'AXMAD DONISH'}
        billing = {**LIVE_COMPANY['companyBillingAddress'], 'streetName': "Ahmad Donish MFY, Namuna ko'chasi, 15-uy",
                   'district': {'name_uz_latn': 'Buxoro şahar'}}
        with answer({**LIVE_COMPANY, 'company': company, 'companyBillingAddress': billing}):
            address = self.fetch(tin='123456789').json()['address']
        self.assertEqual(address, "Buxoro viloyati, Buxoro shahar, Ahmad Donish MFY, Namuna ko'chasi, 15-uy")

    def test_warning_about_a_company_that_is_not_active(self):
        closed = {'statusDetail': {'name_uz_latn': 'Tugatilgan', 'group': 'LIQUIDATED'}}
        for changes, warning in (
            (closed, 'Tugatilgan'), ({'liquidationDate': '01.01.2026', 'statusDetail': None}, 'faol emas'),
        ):
            with answer({**LIVE_COMPANY, 'company': {**LIVE_COMPANY['company'], **changes}}):
                self.assertEqual(self.fetch(tin='123456789').json()['warning'], warning)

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


# Shortened from the example in Didox's documentation.
DIDOX_INFO = {
    'tin': '123456789', 'name': '"NAMUNA" MAS\'ULIYATI CHEKLANGAN JAMIYAT', 'address': 'Toshkent, Namuna 1',
    'mfo': '00001', 'account': '20208000000000000001', 'director': 'TESTOV TEST TESTOVICH',
}


class FakeDidox:
    """Answers like api-partners.didox.uz and counts the logins."""

    @contextmanager
    def answering(self, soliq=({}, 404)):
        # users.didox and users.soliq share the requests library, so one function answers for both.
        def get(url, **kwargs):
            if 'didox' in url:
                return self.get(url, **kwargs)
            return Mock(status_code=soliq[1], json=Mock(return_value=soliq[0]))
        with patch('requests.get', get), patch('requests.post', self.post):
            yield

    def __init__(self, info=DIDOX_INFO, login=(200, {'token': 't1'}), info_status=(200,)):
        self.info, self.login, self.info_status = info, login, list(info_status)
        self.logins, self.paths = 0, []

    def post(self, url, json, headers, timeout):
        self.logins += 1
        self.password, self.partner = json['password'], headers['Partner-Authorization']
        status, data = self.login
        return Mock(status_code=status, json=Mock(return_value=data), text=str(data))

    def get(self, url, headers, timeout):
        self.paths.append(url.split('.uz')[1])
        if url.endswith('/banks/all'):
            return Mock(status_code=200, json=lambda: [{'bankId': '00001', 'name': 'Namuna bank'}])
        status = self.info_status.pop(0) if len(self.info_status) > 1 else self.info_status[0]
        return Mock(status_code=status, json=lambda: self.info)


@override_settings(SOLIQ_API_KEY='k')
class DidoxLookupTests(TestCase):
    def setUp(self):
        self.account = DidoxSettings.objects.create(
            pk=DidoxSettings.PK, enabled=True, partner_token='p', login='300000000', password='s')
        self.client.force_login(User.objects.create_user('operator'))

    def fetch(self, didox, soliq=({}, 404), **params):
        with didox.answering(soliq):
            return self.client.get(reverse('users:fetch_company'), params)

    def test_bank_details_are_added_to_the_soliq_answer(self):
        didox = FakeDidox()
        fields = self.fetch(didox, (LIVE_COMPANY, 200), tin='123456789').json()
        self.assertEqual(fields['client_name'], '"TEST SAVDO" MAS\'ULIYATI CHEKLANGAN JAMIYAT')
        self.assertEqual((fields['account_number'], fields['mfo'], fields['bank_address']),
                         ('20208000000000000001', '00001', 'Namuna bank'))
        self.assertEqual(fields['source'], 'soliq.uz va Didox')
        self.assertEqual((didox.password, didox.partner), ('s', 'p'))

    def test_saved_bank_name_wins(self):
        Client_company.objects.create(tin_number='1', mfo='00001', bank_address='Bizdagi nom')
        self.assertEqual(self.fetch(FakeDidox(), tin='123456789').json()['bank_address'], 'Bizdagi nom')

    def test_didox_alone_is_enough(self):
        fields = self.fetch(FakeDidox(), ({}, 500), tin='123456789').json()
        self.assertEqual((fields['client_name'], fields['source']), (DIDOX_INFO['name'], 'Didox'))

    def test_yatt_and_person_without_passport(self):
        info = {**DIDOX_INFO, 'name': 'KARIMOV ANVAR', 'director': ''}
        fields = self.fetch(FakeDidox(info), pinfl='12345678901234').json()
        self.assertEqual((fields['client_name'], fields['head_of_company']), ('KARIMOV ANVAR', 'KARIMOV ANVAR'))
        fields = self.fetch(FakeDidox(info), pinfl='12345678901234', kind='person').json()
        self.assertEqual((fields['client_name'], fields['head_of_company']), ('KARIMOV ANVAR', ''))

    def test_person_does_not_get_the_business_name_and_address(self):
        fields = self.fetch(FakeDidox(info_status=[404]), (YATT, 200), pinfl='12345678901234',
                            passport_series='AA1234567', kind='person').json()
        self.assertEqual((fields['client_name'], fields['address']), ('KARIMOV ANVAR OLIMOVICH', ''))
        self.assertEqual((fields['phone_number'], fields['source']), ('+998901234567', 'soliq.uz'))

    def test_unknown_everywhere_is_404(self):
        self.assertEqual(self.fetch(FakeDidox(info_status=[422]), tin='123456789').status_code, 404)

    def test_didox_failure_keeps_the_soliq_answer(self):
        with self.assertLogs('users.lookup', 'WARNING'):
            response = self.fetch(FakeDidox(info_status=[500]), (LIVE_COMPANY, 200), tin='123456789')
        self.assertEqual((response.status_code, response.json()['source']), (200, 'soliq.uz'))
        with self.assertLogs('users.lookup', 'WARNING'):
            self.assertEqual(self.fetch(FakeDidox(info_status=[500]), pinfl='12345678901234').status_code, 502)

    def test_login_is_reused_and_repeated_once_when_the_token_ends(self):
        didox = FakeDidox()
        self.fetch(didox, tin='123456789')
        self.fetch(didox, tin='123456789')
        self.assertEqual((didox.logins, didox.paths.count('/v1/banks/all')), (1, 1))
        didox.info_status = [401, 200]
        self.assertEqual(self.fetch(didox, tin='123456789').status_code, 200)
        self.assertEqual(didox.logins, 2)

    def test_nothing_is_sent_while_didox_is_off(self):
        DidoxSettings.objects.update(enabled=False)
        didox = FakeDidox()
        fields = self.fetch(didox, (LIVE_COMPANY, 200), tin='123456789').json()
        self.assertEqual((fields['source'], fields.get('account_number', '')), ('soliq.uz', ''))
        response = self.fetch(didox, pinfl='12345678901234')
        self.assertEqual((response.status_code, response.json()['need_passport']), (400, True))
        self.assertEqual((didox.logins, didox.paths), (0, []))

    def test_refused_password_turns_didox_off(self):
        """Didox blocks the account for good after 25 wrong passwords."""
        didox = FakeDidox(login=(422, 'Incorrect login'))
        with self.assertLogs('users', 'WARNING'):
            for _ in range(3):
                self.assertEqual(self.fetch(didox, (LIVE_COMPANY, 200), tin='123456789').json()['source'], 'soliq.uz')
        self.assertEqual(didox.logins, 1)
        self.account.refresh_from_db()
        self.assertEqual((self.account.enabled, self.account.password), (False, ''))
        self.assertIn('422', self.account.last_error)

    def test_login_waits_after_a_failure(self):
        for status in (429, 500):
            DidoxSettings.objects.update(retry_at=None)
            didox = FakeDidox(login=(status, ''))
            with self.subTest(status), self.assertLogs('users', 'WARNING'):
                for _ in range(3):
                    self.fetch(didox, (LIVE_COMPANY, 200), tin='123456789')
                self.assertEqual(didox.logins, 1)
                self.assertTrue(DidoxSettings.objects.get().enabled)

    def test_field_list_hides_the_values(self):
        out = io.StringIO()
        with FakeDidox().answering():
            call_command('didox_check', '123456789', stdout=out)
        self.assertIn('account: str', out.getvalue())
        self.assertNotIn('20208', out.getvalue())
        DidoxSettings.objects.update(enabled=False)
        with self.assertRaises(CommandError):
            call_command('didox_check', '123456789')

    def test_bank_by_mfo_asks_didox_for_an_unknown_bank(self):
        with FakeDidox().answering():
            for mfo, bank in (('00001', 'Namuna bank'), ('99999', '')):
                response = self.client.get(reverse('users:bank_by_mfo'), {'mfo': mfo})
                self.assertEqual(response.json(), {'bank_address': bank})


class DidoxPageTests(TestCase):
    def setUp(self):
        department = Department.objects.create(tin_number='1', category='1')
        self.user = User.objects.create_user('boss')
        self.profile = UserProfile.objects.create(user=self.user, role='superadmin', department=department)
        self.client.force_login(self.user)

    def save(self, didox=None, **data):
        with (didox or FakeDidox()).answering():
            return self.client.post(reverse('users:didox'), {
                'action': 'on', 'partner_token': 'maxfiy-token', 'login': '300000000', 'password': 'maxfiy-parol', **data,
            }, follow=True)

    def test_only_for_the_top_admin(self):
        for role in ('moder', 'regionaladmin'):
            UserProfile.objects.update(role=role)
            self.assertEqual(self.client.get(reverse('users:didox')).status_code, 403)
            self.assertEqual(self.save().status_code, 403)
            self.assertNotContains(self.client.get(reverse('users:departments')), reverse('users:didox'))
        self.assertFalse(DidoxSettings.objects.exists())
        UserProfile.objects.update(role='superadmin')
        self.assertContains(self.client.get(reverse('panel:users')), reverse('users:didox'))
        self.client.force_login(User.objects.create_superuser('root'))
        self.assertEqual(self.client.get(reverse('users:didox')).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('users:didox')).status_code, 302)

    def test_turn_on_and_off(self):
        self.assertContains(self.client.get(reverse('users:didox')), "O'chirilgan")
        didox = FakeDidox()
        response = self.save(didox)
        self.assertContains(response, 'Yoqilgan')
        self.assertNotContains(response, 'maxfiy')  # saved secrets never reach the browser
        self.assertEqual((didox.logins, didox.partner, didox.password), (1, 'maxfiy-token', 'maxfiy-parol'))

        self.save(partner_token='', password='')  # empty keeps the saved ones
        saved = DidoxSettings.objects.get()
        self.assertEqual((saved.partner_token, saved.password, saved.enabled), ('maxfiy-token', 'maxfiy-parol', True))

        didox = FakeDidox()
        self.assertContains(self.save(didox, action='off'), "O'chirilgan")
        saved.refresh_from_db()
        self.assertEqual((saved.enabled, saved.partner_token, didox.logins), (False, 'maxfiy-token', 0))

    def test_refused_password_has_to_be_typed_again(self):
        didox = FakeDidox(login=(422, ''))
        with self.assertLogs('users.didox'):
            response = self.save(didox)
        self.assertContains(response, 'kod 422')
        self.assertContains(response, "O'chirilgan")
        self.assertContains(self.save(didox, password=''), "Bu maydonni to&#x27;ldiring.")
        self.assertEqual(didox.logins, 1)

    def test_wrong_input_sends_nothing(self):
        for data in ({'login': '123'}, {'login': '../../x'}, {'login': ''}, {'partner_token': ''}, {'password': ''}):
            didox = FakeDidox()
            with self.subTest(data):
                self.assertNotContains(self.save(didox, **data), 'Yoqilgan')
                self.assertEqual(didox.logins, 0)
                self.assertFalse(DidoxSettings.objects.exists())
