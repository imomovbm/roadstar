from unittest.mock import patch

import requests
from django.contrib.auth.models import User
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
        for name in ('fetch_company', 'check_company', 'check_person', 'create_user'):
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
        with patch('users.views.requests.get', side_effect=requests.Timeout), self.assertLogs('users.views'):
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
