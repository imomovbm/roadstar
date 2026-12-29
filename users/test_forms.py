"""Forms answer wrong input with a message, never with an error page. And the login leads back to the page."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from products.models import Mahsulot
from users.models import Client_company, Client_Person, Department, UserProfile

LONG = 'x' * 300


class FormTests(TestCase):
    def setUp(self):
        self.department = Department.objects.create(tin_number='300000000', department_name='Bir', category='1')
        self.other = Department.objects.create(tin_number='300000001', department_name='Ikki', category='1')
        self.user = User.objects.create_user('operator', password='eski-parol-7')
        self.profile = UserProfile.objects.create(user=self.user, role='superadmin', department=self.department)
        self.client.force_login(self.user)

    def send(self, view, page=None, **data):
        """Post a form and follow it to the page with the message."""
        return self.client.post(reverse(view), data, follow=True, headers={'referer': page} if page else {})

    def test_department_with_the_inn_of_another(self):
        page = 'http://testserver' + reverse('users:edit_department', args=[self.department.pk])
        answer = self.send('users:save_department', page, department_id=self.department.pk, tin_number='300000001', department='Bir', category='1')
        self.assertRedirects(answer, page)
        self.assertContains(answer, 'bu INN boshqa tashkilotga tegishli')
        self.department.refresh_from_db()
        self.assertEqual(self.department.tin_number, '300000000')

    def test_a_refused_department_leaves_nothing_behind(self):
        self.assertContains(self.send('users:save_department', tin_number='5', department=LONG, category='1'), 'juda uzun')
        self.assertContains(self.send('users:save_department', tin_number='', department='X', category='1'), 'Saqlanmadi')
        self.assertEqual(Department.objects.count(), 2)

    def test_texts_and_numbers_that_do_not_fit(self):
        for name, data in (
            ('users:save_client_company', {'tin_number': '5', 'client_name': 'A', 'head_of_company': LONG}),
            ('users:save_client_person', {'pinfl': '5', 'client_name': 'A', 'head_of_company': LONG}),
            ('products:save', {'name': LONG, 'category': '1'}),
            ('products:save', {'name': 'A', 'category': '1', 'cost': '9' * 25}),
            ('users:save_profile', {'id': self.user.pk, 'first_name': 'Ali', 'phone': LONG}),
        ):
            with self.subTest(name):
                self.assertContains(self.send(name, **data), 'Saqlanmadi: maydonlardan biri juda uzun')
        self.assertFalse(Client_company.objects.exists() or Client_Person.objects.exists() or Mahsulot.objects.exists())
        self.assertEqual(User.objects.get().first_name, '')  # the name goes with the phone

    def test_yatt_that_gets_an_inn_stays_one_client(self):
        yatt = Client_company.objects.create(client_name='Eski', pinfl_number_if_yatt='12345678901234')
        self.send('users:save_client_company', client_name='Yangi', tin_number='123456789', pinfl_number='12345678901234')
        yatt.refresh_from_db()
        self.assertEqual((yatt.client_name, yatt.tin_number, Client_company.objects.count()), ('Yangi', '123456789', 1))

    def test_person_without_a_number_is_not_mixed_up_with_another(self):
        Client_Person.objects.create(client_name='Eski', pinfl='')
        self.assertContains(self.send('users:save_client_person', client_name='Yangi', pinfl=''), 'JSHSHIRni kiriting.')
        self.assertEqual(Client_Person.objects.get().client_name, 'Eski')

    def test_own_password_follows_the_same_rules_as_in_the_panel(self):
        def change(new):
            return self.send('users:save_password', id=self.user.pk, password='eski-parol-7', newpassword=new, renewpassword=new)

        self.assertContains(change('12345678'), "Parolda raqamdan tashqari harf ham bo&#x27;lsin.")
        self.assertContains(change('abc'), 'kamida 8 ta belgidan')
        self.assertContains(change('yangi-parol-8'), 'Parol yangilandi.')

    def test_strange_requests(self):
        self.assertContains(self.client.post(reverse('users:choose_department'), {'department': 'abc'}), 'tashkilotni tanlang')
        with self.assertLogs('django.request', 'WARNING'):
            for url in ('/contracts/?q=%00', '/users/client-company?q=a%00', '/users/api/search/?q=a%00b'):
                self.assertEqual(self.client.get(url).status_code, 400, url)
            self.assertEqual(self.client.post(reverse('users:save_client_company'), {'client_name': 'a\0'}).status_code, 400)


class LoginTests(TestCase):
    def setUp(self):
        department = Department.objects.create(tin_number='300000000', category='1')
        user = User.objects.create_user('operator', password='parol')
        UserProfile.objects.create(user=user, role='moder', department=department)
        self.product = Mahsulot.objects.create(item_name='Damas', category='1')

    def login(self, url, **data):
        return self.client.post(url, {'username': 'operator', 'password': 'parol', **data})

    def test_login_opens_the_page_that_asked_for_it(self):
        page = '/contracts/?q=damas&contract_status=open'
        login = self.client.get(page)
        self.assertEqual(login.status_code, 302)
        form = self.client.get(login.url)
        self.assertContains(form, 'name="next" value="/contracts/?q=damas&amp;contract_status=open"')
        failed = self.login(reverse('users:login'), password='xato', next=page)
        self.assertContains(failed, 'name="next"')
        self.assertRedirects(self.login(reverse('users:login'), next=page), page)

    def test_after_a_button_the_page_of_the_button_opens(self):
        page = 'http://testserver' + reverse('products:edit', args=[self.product.pk])
        answer = self.client.post(reverse('products:archive', args=[self.product.pk]), headers={'referer': page})
        self.assertRedirects(self.login(reverse('users:login'), next=self.client.get(answer.url).context['next']), page)

    def test_never_to_another_site(self):
        for address in ('https://example.com/', '//example.com', 'javascript:alert(1)'):
            self.assertRedirects(self.login(reverse('users:login'), next=address), reverse('users:choose_department'))
            self.client.logout()

    def test_empty_form(self):
        self.assertContains(self.client.post(reverse('users:login')), 'Login yoki parol noto')
