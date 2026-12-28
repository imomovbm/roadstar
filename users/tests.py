import io
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.management import call_command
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
# The contact fields the forms have always read. The live answer above has none.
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
            'warning': '',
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
            'warning': '',
        })

    def test_house_and_flat_are_part_of_the_address(self):
        billing = {**LIVE_COMPANY['companyBillingAddress'], 'house': 12, 'flat': '3A'}
        with answer({**LIVE_COMPANY, 'companyBillingAddress': billing}):
            address = self.fetch(tin='123456789').json()['address']
        self.assertTrue(address.endswith('NAVOIY, 12-uy, 3A'), address)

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
