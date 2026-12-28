from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from products.models import Mahsulot
from users.models import Department, UserProfile


class ProductTests(TestCase):
    def setUp(self):
        user = User.objects.create_user('operator')
        UserProfile.objects.create(user=user, role='moder', department=Department.objects.create(
            department_name='Bir', tin_number='300000000', category='1'))
        self.client.force_login(user)
        self.product = Mahsulot.objects.create(item_name='Isuzu NPR', code='0870', category='1', default_cost=5)
        Mahsulot.objects.create(item_name='Filtr', category='2')

    def names(self, **params):
        return [product.item_name for product in self.client.get(reverse('products:index'), params).context['page']]

    def test_list_shows_the_department_category(self):
        self.assertEqual(self.names(), ['Isuzu NPR'])
        self.assertEqual(self.names(q='npr 08'), ['Isuzu NPR'])
        self.assertEqual(self.names(q='filtr'), [])

    def test_archive_and_back(self):
        url = reverse('products:archive', args=[self.product.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.assertEqual((self.names(), self.names(status='archived')), ([], ['Isuzu NPR']))
        self.client.post(url)
        self.assertEqual(self.names(), ['Isuzu NPR'])

    def test_price_is_accepted_with_spaces(self):
        self.client.post(reverse('products:save'), {
            'product_id': self.product.pk, 'name': 'Isuzu NPR', 'category': '1', 'cost': '1 250\u00a0000'})
        self.product.refresh_from_db()
        self.assertEqual(self.product.default_cost, 1250000)
