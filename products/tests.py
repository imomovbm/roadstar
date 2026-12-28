from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from products import kinds
from products.models import Mahsulot
from users.models import Department, UserProfile
from users.templatetags.ui import thing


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

    def test_pictures_on_the_list_and_the_product_page(self):
        Mahsulot.objects.create(item_name='Isuzu FVR samosval', category='1', default_cost=1)
        page = self.client.get(reverse('products:index'))
        self.assertContains(page, 'thing-tipper', count=1)
        self.assertContains(page, 'thing-lorry', count=1)
        self.assertContains(page, 'Samosval: ')  # for people who do not see the picture
        page = self.client.get(reverse('products:edit', args=[self.product.pk]))
        self.assertContains(page, 'data-kind="lorry"')
        self.assertContains(page, '<label class="picture" data-thing=', count=len(kinds.KINDS))

    def test_picture_chosen_by_hand(self):
        def save(**values):
            self.client.post(reverse('products:save'), {
                'product_id': self.product.pk, 'name': 'Isuzu NPR', 'category': '1', 'cost': '5', **values})
            self.product.refresh_from_db()
            return kinds.kind_of(self.product).slug

        self.assertEqual(save(picture='bus'), 'bus')
        self.assertContains(self.client.get(reverse('products:index')), 'thing-bus')
        self.assertContains(self.client.get(reverse('products:edit', args=[self.product.pk])), 'value="bus" checked')
        self.assertEqual(save(), 'bus')  # a form opened before the update has no such field
        self.assertEqual(save(category='2'), 'part')  # a bus is no part
        self.assertEqual(save(picture='tyre'), 'lorry')
        self.assertEqual(save(picture='no such picture'), 'lorry')
        self.assertEqual((save(picture=''), self.product.picture), ('lorry', ''))

    def test_product_page_without_an_organisation(self):
        UserProfile.objects.update(department=None)
        self.assertContains(self.client.get(reverse('products:create')), 'data-kind="lorry"')


class KindTests(SimpleTestCase):
    def kind(self, name, category='1', measurement='1'):
        return kinds.kind_of(Mahsulot(item_name=name, category=category, measurement=measurement)).slug

    def test_lorries(self):
        for name, slug in {
            'Isuzu FVR 34 samosval': 'tipper', 'КАМАЗ 6520 САМОСВАЛ': 'tipper', 'Isuzu ag‘darma': 'tipper',
            'Kamaz benzovoz': 'tanker', "Yoqilgʻi tashuvchi": 'tanker', 'Howo beton mikser': 'mixer',
            'MAN TGX tyagach': 'tractor', 'Yarimtirkama 13,6 m': 'trailer', 'Полуприцеп': 'trailer',
            'Isuzu manipulyator': 'crane', 'Isuzu NPR refrijerator': 'fridge', 'Labo bortli': 'flatbed',
            'Isuzu NQR 90 furgon': 'van', 'Isuzu avtobus': 'bus', 'Yuk mashinasini rasmiylashtirish xizmati': 'service',
            'Kamaz 6520': 'lorry', 'Ekran': 'lorry', '': 'lorry', None: 'lorry',
        }.items():
            self.assertEqual(self.kind(name), slug, name)

    def test_parts(self):
        for name, slug in {
            'Shina 315/80': 'tyre', 'Tormoz diski': 'brake', 'Moy filtri': 'filter', 'Dvigatel moyi': 'oil',
            'Аккумулятор 190': 'battery', 'Old fara': 'light', 'Samosval porsheni': 'part', None: 'part',
        }.items():
            self.assertEqual(self.kind(name, category='2'), slug, name)
        self.assertEqual(self.kind('G12', category='2', measurement='2'), 'oil')

    def test_every_kind_has_a_picture_and_a_model(self):
        models = (settings.BASE_DIR / 'static/roadstar/js/models.js').read_text(encoding='utf-8')
        for kind in kinds.KINDS:
            self.assertIn(f'class="thing thing-{kind.slug}"', thing(kind.slug))
            self.assertRegex(models, rf'\n  {kind.slug}\(kit\) {{')
