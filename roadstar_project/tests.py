"""The interface in three languages. How to add or change a text: "Languages" in README.md."""
import json
import logging
import re
from collections import Counter
from datetime import timedelta
from gettext import GNUTranslations
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from docx import Document
from openpyxl import Workbook, load_workbook
from reportlab.platypus import Paragraph

from apendos.models import FailedSignIn, SiteError
from apendos.site import site as panel
from contracts import activity
from contracts.activity import SECRET, TRACKED
from contracts.didox_documents import fingerprint
from contracts.models import ActivityLog, Agreement, AgreementContext, ContractNew, ContractTemplate, DidoxDocument, Notification, SavedClause
from contracts.sections import contract_sections, standard_sections, version
from contracts.tests import Fixtures
from products.models import Mahsulot
from roadstar_project.language import translate_stored
from users.models import Client_company, Client_Person, Department, DidoxAccount, DidoxSettings, UserProfile

# Latin words that are written the same way in every language.
SAME = {
    'roadstar', 'uz', 'ru', 'road', 'star', 'sms', 'pdf', 'word', 'excel', 'xls', 'xlsx', 'qr', 'email', 'mail', 'gmail',
    'com', 'firma', 'google', 'didox', 'soliq', 'tasnif', 'ctrl', 'esc', 'aa', 'ab', 'ism', 'o', 'zbekcha', 'english', 'eskiz',
    'ikpu', 'vin', 'ip', 'http', 'testserver', 'b', 'i', 'u', 'z', 'y', 'm', 'h', 'n', 'a', 'j', 'k', 'd',  # d as in 3D
}
TEXT_ATTRIBUTES = {
    'title', 'aria-label', 'placeholder', 'alt', 'data-label', 'data-error', 'data-download', 'data-placeholder',
    'data-confirm', 'data-confirm-title', 'data-confirm-button', 'data-plain',
}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
LOCALE = Path(settings.BASE_DIR) / 'locale'


class PageTexts(HTMLParser):
    """Everything on a page that a person can read, except the contract texts (lang="uz-Cyrl")."""

    def __init__(self, html):
        super().__init__()
        self.found, self.open = [], []
        self.feed(html)

    def add(self, text):
        self.found.append(' '.join(text.split()))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = bool(self.open and self.open[-1][1])
        if attrs.get('lang'):
            hidden = attrs['lang'] == 'uz-Cyrl'
        if not hidden:
            for name, value in attrs.items():
                if name in TEXT_ATTRIBUTES and value:
                    self.add(value)
        if tag not in VOID:
            self.open.append((tag, hidden or tag in ('script', 'style')))

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if data.strip() and not (self.open and self.open[-1][1]):
            self.add(data)


def latin_words(text):
    # names, but "imzo" alone is an Uzbek word
    text = re.sub(r'E-IMZO|API-KEY|(info@)?yt\.uz|\.env|DEPLOY\.md|DEBUG=True|NOTIFICATIONS_BACKGROUND=False|SOLIQ_API_KEY|SITE_EMAIL_PASSWORD', '', text)
    return {word.lower() for word in re.findall(r'[A-Za-z]+', text)} - SAME


def speak(client, language):
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language


def read_po(path):
    """[(context, id, text)] of a catalogue."""
    entries, field, values = [], None, {}
    for line in path.read_text(encoding='utf-8').splitlines() + ['']:
        match = re.match(r'(msgctxt|msgid|msgstr)\s+(".*")$', line)
        if match:
            field = match[1]
            values[field] = json.loads(match[2])
        elif line.startswith('"'):
            values[field] += json.loads(line)
        elif not line and values:
            entries.append((values.get('msgctxt'), values['msgid'], values['msgstr']))
            values = {}
    return [entry for entry in entries if entry[1]]


class CatalogueTests(SimpleTestCase):
    def catalogues(self):
        for language in ('ru', 'en'):
            for domain in ('django', 'djangojs'):
                yield LOCALE / language / 'LC_MESSAGES' / f'{domain}.po'
        yield LOCALE / 'uz' / 'LC_MESSAGES' / 'django.po'  # what Django's own Uzbek texts lack

    def test_every_text_is_translated(self):
        for path in self.catalogues():
            source = path.read_text(encoding='utf-8')
            self.assertNotIn('fuzzy', source, path)
            self.assertNotIn('#~', source, path)
            self.assertEqual([entry[1] for entry in read_po(path) if not entry[2]], [], path)

    def test_translations_keep_the_placeholders_and_tags(self):
        find = lambda text: Counter(re.findall(r'%\(\w+\)s|%%|%s|</?\w+>', text))
        for path in self.catalogues():
            for _context, source, text in read_po(path):
                self.assertEqual(find(source), find(text), f'{path}: {source}')

    def test_compiled_files_are_up_to_date(self):
        """A server without the gettext tools uses the .mo files from git."""
        for path in self.catalogues():
            with path.with_suffix('.mo').open('rb') as file:
                compiled = GNUTranslations(file)
            for context, source, text in read_po(path):
                saved = compiled.pgettext(context, source) if context else compiled.gettext(source)
                self.assertEqual(saved, text, f'{path}: run manage.py compilemessages')

    def test_every_text_in_the_scripts_is_in_the_catalogue(self):
        known = {entry[1] for entry in read_po(LOCALE / 'ru' / 'LC_MESSAGES' / 'djangojs.po')}
        used = set()
        for path in (Path(settings.BASE_DIR) / 'static/roadstar/js').glob('*.js'):
            for match in re.finditer(r"""\bgettext\(\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""", path.read_text(encoding='utf-8')):
                text = match[1][1:-1]
                used.add(re.sub(r'\\(.)', r'\1', text))
        self.assertGreater(len(used), 30)
        self.assertEqual(used - known, set())


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p')
class SwitchTests(Fixtures, TestCase):
    def test_everyone_starts_in_uzbek(self):
        for header in ('ru', 'en-US,en;q=0.9'):
            page = self.client.get(reverse('users:index'), headers={'accept-language': header})
            self.assertContains(page, '<html lang="uz"')
            self.assertContains(page, 'Bosh sahifa')
            self.assertEqual(page.headers['Content-Language'], 'uz')

    def test_switch_changes_the_language_and_stays_on_the_page(self):
        here = reverse('contracts:index') + '?contract_status=open&q=a'
        for language, title in (('ru', 'Договоры'), ('en', 'Contracts'), ('uz', 'Shartnomalar')):
            response = self.client.post(
                reverse('set_language'), {'language': language}, headers={'referer': f'http://testserver{here}'})
            self.assertRedirects(response, f'http://testserver{here}', fetch_redirect_response=False)
            cookie = response.cookies[settings.LANGUAGE_COOKIE_NAME]
            self.assertGreater(cookie['max-age'], 300 * 24 * 3600)
            self.assertContains(self.client.get(here), f'<h1>{title}</h1>')

    def test_switch_does_not_lead_to_another_site(self):
        response = self.client.post(
            reverse('set_language'), {'language': 'ru', 'next': 'https://example.com/'},
            headers={'referer': 'https://example.com/'})
        self.assertRedirects(response, '/', fetch_redirect_response=False)

    def test_unknown_language_falls_back_to_uzbek(self):
        for language in ('de', '', '../../etc'):
            speak(self.client, language)
            self.assertContains(self.client.get(reverse('users:index')), '<html lang="uz"')

    def test_sign_in_page_has_the_switch(self):
        self.client.logout()
        speak(self.client, 'ru')
        page = self.client.get(reverse('users:login'))
        self.assertContains(page, 'Войти')
        self.assertContains(page, f'action="{reverse("set_language")}"')
        page = self.client.post(reverse('users:login'), {'username': 'operator', 'password': 'xato'})
        self.assertContains(page, 'Неверный логин или пароль')

    def test_language_of_one_person_does_not_reach_the_next(self):
        speak(self.client, 'ru')
        self.client.get(reverse('users:index'))
        self.client.cookies.clear()
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('users:index')), 'Bosh sahifa')

    def test_texts_for_the_scripts(self):
        for language, text in (('uz', None), ('ru', 'Подтвердить'), ('en', 'Confirm')):
            speak(self.client, language)
            page = self.client.get(reverse('users:index')).content.decode()
            url = re.search(rf'src="(/texts/{language}\.js\?v=\w+)"', page)[1]
            self.assertLess(page.index(url), page.index('js/app.js'))
            script = self.client.get(url)
            self.assertEqual(script.headers['Content-Type'], 'text/javascript; charset=utf-8')
            self.assertIn('immutable', script.headers['Cache-Control'])
            catalogue = script.content.decode()
            self.assertIn('gettext', catalogue)
            if text:
                self.assertIn(text, json.loads(re.search(r'const newcatalog = ({.*?});', catalogue, re.S)[1]).values())
        self.assertEqual(self.client.get('/texts/de.js').status_code, 404)


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p')
class TranslatedPagesTests(TestCase):
    """All data here is Cyrillic, so a Latin word on a Russian page is a text that nobody translated."""

    @classmethod
    def setUpTestData(cls):
        cls.department = Department.objects.create(
            department_name='Наша фирма', tin_number='300000000', category='1', head_of_company='Каримов',
            address='Бухара', bank_address='Банк')
        cls.other = Department.objects.create(department_name='Вторая фирма', category='2')
        cls.user = User.objects.create_superuser('оператор', password='pass', first_name='Анвар', last_name='Каримов')
        UserProfile.objects.create(user=cls.user, role='superadmin', department=cls.department)
        cls.clerk = User.objects.create_user('кассир', first_name='Лола')
        UserProfile.objects.create(user=cls.clerk, role='moder').departments.add(cls.department)
        cls.root = User.objects.create_superuser('директор')
        cls.gone = User.objects.create_user('ушёл', is_active=False)  # without a profile
        Mahsulot.objects.create(item_name='Услуга', category='1')
        cls.product = Mahsulot.objects.create(
            item_name='Дамас', category='1', measurement='1', default_cost=1000, code='1 масло')
        cls.other_product = Mahsulot.objects.create(item_name='Старый', category='2', measurement='2', deleted=True)
        cls.company = Client_company.objects.create(
            client_name='Альфа', tin_number='111111111', verified=True, phone_number='+998901234567')
        cls.yatt = Client_company.objects.create(client_name='Бета', pinfl_number_if_yatt='12345678901234')
        cls.person = Client_Person.objects.create(client_name='Гамма', pinfl='22345678901234')

        def contract(number, **fields):
            return ContractNew.objects.create(
                partner=cls.department, author=cls.user, code=str(number), summ=1_120_000 * number, manager='Валиев', **fields)

        cls.opened = contract(1, client_company=cls.company, is_public=True)
        cls.closed = contract(2, client_company=cls.yatt, done_deal=True, is_public=True)
        cls.cancelled = contract(3, client_person=cls.person, canceled=True, is_public=True)
        cls.draft = contract(4, client_person=cls.person)
        cls.foreign = ContractNew.objects.create(partner=cls.other, code='5', client_company=cls.company)
        for item in (cls.opened, cls.closed, cls.cancelled, cls.draft):
            item.contract_items.create(item=cls.product, amount=2, cost=560_000 * int(item.code))
        ContractTemplate.objects.create(department=cls.other, sections=[{'header': 'Я', 'std': 2, 'clauses': [{'text': 'матн', 'std': '2.1'}]}])
        cls.agreement = Agreement.objects.create(contract=cls.opened, code=1, is_public=True)
        AgreementContext.objects.create(agreement_num=cls.agreement, paragraph_number='2', paragraph_text='матн')
        cls.agreement_goods = Agreement.objects.create(contract=cls.opened, code=2, summ=5_600_000)
        for item, amount, cost in ((cls.product, 3, 1_000_000), (cls.other_product, 1, 2_600_000)):
            cls.agreement_goods.items.create(item=item, amount=amount, cost=cost, note='белый')
        ContractNew.objects.filter(pk=cls.opened.pk).update(goods_agreement=cls.agreement_goods)
        cls.agreement_draft = Agreement.objects.create(contract=cls.opened, code=3)
        for status, error in (('failed', "Shartnoma o'chirilgan"), ('sent', ''), ('pending', ''), ('sending', ''),
                              ('failed', "Didox hisobi bloklangan (kod 422). Didox bilan bog'laning.")):
            for channel in ('sms', 'email'):
                Notification.objects.create(
                    contract=cls.opened, channel=channel, recipient='+998901234567', body='матн', status=status, last_error=error)
        cls.opened.notifications.filter(channel='email').update(read_at=timezone.now(), read_by=cls.user)
        DidoxSettings.objects.create(
            pk=DidoxSettings.PK, enabled=True, partner_token='я', login=cls.department.tin_number,
            last_error="Didox javob bermadi. Keyinroq qayta urinib ko'ring.")
        DidoxAccount.objects.create(department=cls.other, last_error="Didox hisobi bloklangan (kod 423). Didox bilan bog'laning.")
        cls.in_didox = {}
        for number, status in enumerate(['', *dict(DidoxDocument.STATUS_CHOICES)], 10):
            cls.in_didox[status] = contract(number, client_company=cls.company, is_public=True)
            DidoxDocument.objects.create(
                contract=cls.in_didox[status], status=status, doc_id='1' * 32, comment='Цена', sent_by=cls.user, sent_at=timezone.now(),
                checked_at=timezone.now(), last_error='' if status == 'draft' else "Didox hujjatni qabul qilmadi (kod 422).")
        # every kind of entry in the log, with every field
        for model, _name in activity.KINDS.values():
            names = [*TRACKED.get(model, ()), *(TRACKED[UserProfile] if model is User else [])]
            for event, _title in ActivityLog.EVENT_CHOICES:
                ActivityLog.objects.create(
                    author=cls.user, event=event, label='Имя', object_id=1,
                    content_type=ContentType.objects.get_for_model(model),
                    changes=[[name, None if name in SECRET else True, None if name in SECRET else 'я' * 200] for name in names])
        ActivityLog.objects.create(event='edit', label='№ 1', object_id=1, content_type=ContentType.objects.get_for_model(ContractNew),
                                   changes=[['point 2', 'я', 'ю'], ['point 2.1', 'я', None], ['goods', None, 'я'], ['text', None, None]])
        ActivityLog.objects.create(event='edit', label='я', object_id=1, content_type=ContentType.objects.get_for_model(Mahsulot),
                                   changes=[['category', '1', '2'], ['measurement', '1', '2']])
        ActivityLog.objects.create(event='edit', label='я', object_id=1, content_type=ContentType.objects.get_for_model(User),
                                   changes=[['role', 'moder', 'regionaladmin'], ['is_active', False, True]])

    def setUp(self):
        self.client.force_login(self.user)
        for method in ('get', 'post'):  # soliq.uz and Didox do not answer
            fake = patch(f'requests.{method}', side_effect=requests.Timeout)
            fake.start()
            self.addCleanup(fake.stop)
        logging.disable(logging.ERROR)
        self.addCleanup(logging.disable, logging.NOTSET)

    def pages(self):
        pk = self.opened.pk
        for item in (self.opened, self.closed, self.cancelled, self.draft, self.foreign, *self.in_didox.values()):
            yield reverse('contracts:detail', args=[item.pk])
        for name in ('users:index', 'users:choose_department', 'users:user_profile', 'users:departments',
                     'users:create_department', 'users:didox', 'users:client_company', 'users:create_client_company',
                     'users:create_client_yatt', 'users:client_person', 'users:create_client_person',
                     'panel:users', 'panel:create_user', 'panel:companies', 'users:activity', 'contracts:messages',
                     'contracts:index', 'contracts:create_contract_company', 'contracts:create_contract_yatt',
                     'contracts:create_contract_person', 'products:index', 'products:create', 'sms_gate:index'):
            yield reverse(name)
        for name, args in (
            ('users:edit_department', [self.department.pk]), ('users:edit_client_company', [self.company.pk]),
            ('users:edit_client_company', [self.yatt.pk]), ('users:edit_client_person', [self.person.pk]),
            ('contracts:context', [pk]), ('contracts:context', [self.draft.pk]),
            ('contracts:template', [self.department.pk]), ('contracts:template', [self.other.pk]),
            ('contracts:additional', [pk, self.agreement.pk]), ('contracts:additional', [pk, self.agreement_draft.pk]),
            ('contracts:additional', [pk, self.agreement_goods.pk]), ('contracts:add_additional', [pk]),
            ('contracts:edit_additional', [pk, self.agreement_draft.pk]), ('contracts:add_additional', [self.closed.pk]),
            ('contracts:edit_contract_company', [pk]), ('contracts:edit_contract_yatt', [self.closed.pk]),
            ('contracts:edit_contract_person', [self.draft.pk]), ('contracts:edit_contract_company', [self.foreign.pk]),
            ('products:edit', [self.product.pk]), ('panel:edit_user', [self.user.pk]), ('panel:edit_user', [self.clerk.pk]),
            ('panel:edit_user', [self.root.pk]), ('panel:edit_user', [self.gone.pk]),
            ('panel:contract_number', [self.department.pk]), ('panel:contract_number', [self.other.pk]),
            ('users:didox_account', [self.department.pk]), ('users:didox_account', [self.other.pk]),
        ):
            yield reverse(name, args=args)
        yield reverse('contracts:create_contract_company') + f'?copy={pk}'
        yield reverse('contracts:template', args=[self.department.pk]) + f'?from={self.other.pk}'
        yield reverse('users:index') + '?scope=all'
        for name in ('users:client_company', 'users:client_person', 'contracts:index', 'products:index',
                     'users:activity', 'contracts:messages'):
            yield reverse(name) + '?q=нет+такого'
        for page in (2, 3):
            yield reverse('users:activity') + f'?page={page}'
        yield reverse('products:index') + '?status=archived'
        yield reverse('panel:users') + '?q=нет'
        yield reverse('contracts:index') + '?from=xx'
        yield '/no/such/page/'

    def texts(self, url, language):
        speak(self.client, language)
        response = self.client.get(url)
        self.assertIn(response.status_code, (200, 302, 403, 404), url)
        return PageTexts(response.content.decode()).found

    def assertTranslated(self, uzbek, russian, english, where):
        self.assertEqual([text for text in russian if latin_words(text)], [], f'{where} in Russian')
        same = {source for _context, source, text in read_po(LOCALE / 'en/LC_MESSAGES/django.po') if source == text}
        left = (set(uzbek) & set(english)) - same
        self.assertEqual([text for text in left if latin_words(text)], [], f'{where} in English')

    @override_settings(DEBUG=False)
    def test_nothing_stays_in_uzbek(self):
        for url in self.pages():
            with self.subTest(url):
                self.assertTranslated(*(self.texts(url, language) for language in ('uz', 'ru', 'en')), url)

    def test_the_panel_of_django(self):
        """/apendos/, with something for each of its checks to find."""
        long_ago = timezone.now() - timedelta(days=100)
        night = timezone.now().replace(hour=20) - timedelta(days=1)  # UTC
        SiteError.objects.create(key='1', title='я', place='я', address='я', details='я', person=self.user)
        SiteError.objects.create(key='2', title='я', solved_at=long_ago)
        for person, login in ((self.clerk, 'кассир'), (self.gone, 'ушёл'), (None, 'па…')):
            FailedSignIn.objects.create(login=login, person=person, count=9, ip='10.0.0.1', browser='я')
        entry = ActivityLog.objects.create(event='edit', label='№ 1', object_id=1, author=self.user, changes=[['summ', 100, 10]],
                                           content_type=ContentType.objects.get_for_model(ContractNew))
        ActivityLog.objects.filter(pk=entry.pk).update(created_at=night)
        SavedClause.objects.create(text='матн', author=self.user)
        Notification.objects.filter(status='pending').update(next_attempt_at=long_ago)
        for fields in ({}, {'deleted': True}, {'canceled': True, 'done_deal': True}):
            ContractNew.objects.create(partner=self.department, code='1', **fields)
        ContractNew.objects.filter(pk=self.opened.pk).update(goods_agreement=None, summ=1)
        User.objects.filter(pk=self.clerk.pk).update(date_joined=long_ago)
        with override_settings(DEBUG=True, SOLIQ_API_KEY=''):
            self.assertEqual(self.client.get('/apendos/').context['fine'], [])
        pages = ['/apendos/', '/apendos/?person=%s' % self.user.pk]
        for model in panel._registry:
            address = reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_changelist')
            pages += [address, f'{address}?q=нет', f'{address}add/']
            for record in model.objects.order_by('-pk')[:12]:
                pages += [f'{address}{record.pk}/change/', f'{address}{record.pk}/change/?_look=1', f'{address}{record.pk}/delete/']
        for url in pages:
            with self.subTest(url):
                self.assertTranslated(*(self.texts(url, language) for language in ('uz', 'ru', 'en')), url)

    @override_settings(EMAIL_HOST_USER='почта@сайт', EMAIL_HOST_PASSWORD='я')
    def test_site_mailbox(self):
        Department.objects.filter(pk=self.other.pk).update(app_password='')
        for url in (reverse('users:departments'), reverse('users:edit_department', args=[self.other.pk])):
            self.assertTranslated(*(self.texts(url, language) for language in ('uz', 'ru', 'en')), url)

    def test_didox_on_the_contract_page(self):
        """What depends on more than the status in Didox."""
        def check(where):
            for status, item in self.in_didox.items():
                url = reverse('contracts:detail', args=[item.pk])
                with self.subTest(where, status=status):
                    self.assertTranslated(*(self.texts(url, language) for language in ('uz', 'ru', 'en')), url)
        draft = self.in_didox['draft']
        DidoxSettings.objects.update(eimzo_key='я')
        DidoxDocument.objects.filter(contract=draft).update(fingerprint=fingerprint(draft))
        self.assertContains(self.client.get(reverse('contracts:detail', args=[draft.pk])), 'id="eimzo"')
        check('signing here')
        ContractNew.objects.update(done_deal=True)
        check('closed')
        ContractNew.objects.update(canceled=True)
        check('cancelled')
        ContractNew.objects.update(done_deal=False, canceled=False)
        Client_company.objects.update(tin_number=None, client_name='', address='')
        check('incomplete')
        DidoxSettings.objects.update(enabled=False)
        check('off')

    def test_messages_after_an_action(self):
        empty = {}
        didox = lambda button, status: (reverse(f'contracts:didox_{button}', args=[self.in_didox[status].pk]), empty)
        account = reverse('users:didox_account', args=[self.other.pk])
        opened, draft = (reverse('contracts:context', args=[item.pk]) for item in (self.opened, self.draft))
        template = reverse('contracts:template', args=[self.department.pk])
        point = {'text': 'матн', 'std': None}
        sections = lambda *rows: {'sections': json.dumps([{'header': header, 'clauses': clauses} for header, clauses in rows])}
        steps = [
            (reverse('contracts:context', args=[self.closed.pk]), empty), (opened, empty), (opened, sections()),
            (opened, sections(('', [point]))), (opened, sections(('я' * 501, [point]))), (opened, sections(('Я', []))),
            (opened, sections(('Я', [{'text': ' '}]))), (opened, sections(('Я', [point] * 101))),
            (opened, sections(*[('Я', [point])] * 61)), (opened, sections(('Я', [point]))),
            (draft, {**sections(('Я', [point])), 'version': version(contract_sections(self.draft))}),
            (template, sections()), (template, sections(('Я', [point]))),
            (template, {**sections(('Я', [point])), 'version': version(standard_sections())}),
            (reverse('contracts:add_additional', args=[self.opened.pk]), empty),
            (reverse('contracts:add_additional', args=[self.opened.pk]), {'text_2_1': 'матн'}),
            (reverse('contracts:edit_additional', args=[self.opened.pk, self.agreement.pk]), empty),
            (reverse('contracts:delete_additional', args=[self.opened.pk, self.agreement.pk]), empty),
            (reverse('contracts:add_additional', args=[self.cancelled.pk]), empty),
            (reverse('contracts:close', args=[self.draft.pk]), empty), (reverse('contracts:cancel', args=[self.opened.pk]), empty),
            (reverse('contracts:delete', args=[self.closed.pk]), empty), (reverse('contracts:delete', args=[self.opened.pk]), empty),
            (reverse('contracts:public_contract', args=[self.draft.pk]), empty),
            (reverse('contracts:create_contract_company'), {'department': self.other.pk}),
            (reverse('contracts:public_agreement', args=[self.opened.pk, self.agreement_draft.pk]), empty),
            (reverse('products:archive', args=[self.product.pk]), empty), (reverse('products:save'), {'name': 'Новый', 'cost': '1'}),
            (reverse('users:save_profile'), {'first_name': 'Анвар'}), (reverse('users:save_password'), {'password': 'x'}),
            (reverse('users:save_client_company'), {'client_name': 'Дельта', 'tin_number': '1'}),
            (reverse('users:save_client_person'), {'client_name': 'Эта', 'pinfl': '1'}),
            (reverse('users:save_department'), {'department': 'Третья', 'tin_number': '1', 'category': '1'}),
            (reverse('users:didox'), {'action': 'eimzo', 'eimzo_key': 'я'}), (reverse('users:didox'), {'action': 'eimzo', 'eimzo_key': 'A7' * 64}),
            (reverse('users:didox'), {'action': 'eimzo'}), (reverse('users:didox'), {'action': 'save'}),
            didox('send', 'gone'), didox('send', 'signed'), didox('check', 'waiting'), didox('delete_draft', 'draft'),
            didox('delete_draft', 'signed'), (reverse('contracts:didox_send', args=[self.closed.pk]), empty),
            (reverse('contracts:context', args=[self.in_didox['signed'].pk]), empty),
            (reverse('contracts:delete', args=[self.in_didox['waiting'].pk]), empty),
            (account, {'action': 'on', 'login': '1'}), (account, {'action': 'on', 'login': '999999999', 'password': 'я'}),
            (account, {'action': 'on', 'login': '12345678901234', 'password': 'я'}), (account, {'action': 'off'}),
            (reverse('panel:create_user'), {'username': 'а б', 'password': '', 'scope': 'some'}),
            (reverse('panel:create_user'), {'username': 'кассир', 'email': 'а', 'role': 'moder', 'scope': 'all', 'password': '12345678'}),
            (reverse('panel:create_user'), {'username': 'кассир2', 'role': 'moder', 'scope': 'all', 'password': 'кассир23'}),
            (reverse('panel:edit_user', args=[self.clerk.pk]), {'username': 'кассир', 'role': 'moder', 'scope': 'all'}),
            (reverse('panel:set_password', args=[self.clerk.pk]), {'password': 'я2'}),
            (reverse('panel:set_password', args=[self.clerk.pk]), {'password': 'кмтр-7483'}),
            (reverse('panel:set_active', args=[self.clerk.pk]), {'active': '0'}),
            (reverse('panel:set_active', args=[self.clerk.pk]), {'active': '1'}),
            (reverse('panel:contract_number', args=[self.department.pk]), {'number': '1'}),
            (reverse('panel:contract_number', args=[self.department.pk]), {'number': 'я'}),
            (reverse('panel:contract_number', args=[self.department.pk]), {'number': '1000000'}),
            (reverse('panel:contract_number', args=[self.department.pk]), {'number': '10'}),
            (reverse('sms_gate:send_sms'), empty),
            (reverse('sms_gate:send_sms'), {'excel_file': lambda: SimpleUploadedFile('a.xlsx', b'?')}),
        ]
        shown = 0
        for url, data in steps:
            with self.subTest(url):
                texts = []
                for language in ('uz', 'ru', 'en'):
                    speak(self.client, language)
                    page = self.client.post(
                        url, {key: value() if callable(value) else value for key, value in data.items()}, follow=True)
                    html = page.content.decode()
                    shown += 'class="alert' in html or 'is-invalid' in html or 'field-error' in html
                    texts.append(PageTexts(html).found)
                self.assertTranslated(*texts, url)
        self.assertGreater(shown, 20)

    def test_answers_for_the_scripts(self):
        """The texts that the pages get as JSON."""
        speak(self.client, 'ru')
        found = self.client.get(reverse('users:global_search'), {'q': 'а'}).json()
        self.assertTrue(found['results'])
        for row in found['results']:
            self.assertEqual(latin_words(f"{row['title']} {row['text']}"), set(), row)
        fetch = lambda **data: self.client.get(reverse('users:fetch_company'), data).json()['error']
        with override_settings(SOLIQ_API_KEY=''):
            self.assertEqual(fetch(tin='999999999'), 'Налоговый сервис не настроен')
        with override_settings(SOLIQ_API_KEY='k'):  # this error comes from another thread
            self.assertEqual(fetch(tin='999999999'), 'Налоговый сервис не ответил')
        self.assertEqual(fetch(tin='1'), 'ИНН, ПИНФЛ или паспорт указан неверно.')
        answer = self.client.post(reverse('contracts:save_clause'), {'text': ' '})
        self.assertEqual((answer.status_code, answer.json()['message']), (400, 'Пункт пуст.'))
        answer = self.client.post(reverse('contracts:preview_context', args=[self.opened.pk]), {'sections': '[]'})
        self.assertEqual(answer.json()['message'], 'В договоре должен быть хотя бы один раздел.')
        company = self.client.get(reverse('users:check_company'), {'tin': '111111111'}).json()
        self.assertEqual(company['type'], 'Юридическое лицо')

    def test_excel_files(self):
        def sheet(name, language):
            speak(self.client, language)
            response = self.client.get(reverse(name), {'export': 'xlsx'})
            rows = [list(row) for row in load_workbook(BytesIO(response.content)).active.iter_rows(values_only=True)]
            return response.headers['Content-Disposition'], rows
        for name in ('contracts:index', 'users:client_company', 'users:client_person'):
            for language in ('ru', 'en'):
                file, rows = sheet(name, language)
                uzbek_file, uzbek = sheet(name, 'uz')
                self.assertNotEqual(file, uzbek_file)
                self.assertRegex(file, r'filename="[a-z]+-\d{4}-\d\d-\d\d\.xlsx"')
                self.assertEqual(len(rows), len(uzbek))
                if language == 'ru':
                    self.assertEqual([cell for row in rows for cell in row if isinstance(cell, str) and latin_words(cell)], [])

    def test_debt_table(self):
        book = Workbook()
        for _ in range(12):
            book.active.append([None] * 11)
        book.active.append(['№ 25 от 01.12.2026'] + [None] * 8 + [5_000_000, None])
        file = BytesIO()
        book.save(file)
        texts = []
        for language in ('uz', 'ru', 'en'):
            speak(self.client, language)
            page = self.client.post(
                reverse('sms_gate:send_sms'), {'excel_file': SimpleUploadedFile('a.xlsx', file.getvalue())}, follow=True)
            texts.append(PageTexts(page.content.decode()).found)
        self.assertTranslated(*texts, 'debts')

    def test_saved_errors(self):
        self.assertEqual(translate_stored('Shartnoma o\'chirilgan'), 'Shartnoma o\'chirilgan')
        with translation.override('ru'):
            self.assertEqual(translate_stored("Didox hisobi bloklangan (kod 422). Didox bilan bog'laning."),
                             'Аккаунт Didox заблокирован (код 422). Свяжитесь с Didox.')
            self.assertEqual(translate_stored('550 No such user 100%'), '550 No such user 100%')
            self.assertEqual(translate_stored('Something else (kod 500)'), 'Something else (kod 500)')
            self.assertEqual(translate_stored(None), '')


@override_settings(NOTIFICATIONS_BACKGROUND=False, ESKIZ_EMAIL='e', ESKIZ_PASSWORD='p', EMAIL_HOST_PASSWORD='')
class ClientTextsTests(Fixtures, TestCase):
    """The language of the person at the screen must not change what the client gets."""

    def test_sms_and_email_stay_in_uzbek(self):
        sent = {}
        for language in ('uz', 'ru', 'en'):
            speak(self.client, language)
            contract = self.create()
            self.client.post(reverse('contracts:close', args=[contract.pk]))
            clean = lambda text: re.sub(r'\d+', '0', text.replace(contract.public_token, 'T'))
            sent[language] = [(n.channel, clean(n.subject), clean(n.body)) for n in contract.notifications.order_by('pk')]
        self.assertGreater(len(sent['uz']), 2)
        self.assertEqual(sent['ru'], sent['uz'])
        self.assertEqual(sent['en'], sent['uz'])

    def test_saved_errors_stay_in_uzbek(self):
        Department.objects.update(app_password='')
        speak(self.client, 'ru')
        contract = self.create()
        with patch('contracts.notifications.EskizSMS'), self.assertLogs('contracts.notifications'):
            call_command('send_notifications', verbosity=0, stdout=StringIO())
        errors = {n.last_error for n in contract.notifications.filter(channel='email')}
        self.assertEqual(errors, {
            "Tashkilotning Gmaili ham, saytning umumiy pochtasi ham sozlanmagan, shuning uchun email yuborilmadi."})
        self.assertContains(self.detail(contract), 'Не настроены ни Gmail организации, ни общая почта сайта')
        self.assertEqual(mail.outbox, [])

    def test_contract_page_and_files_do_not_change(self):
        contract = self.create()
        calls, pages, files = [], [], []
        for language in ('uz', 'ru', 'en'):
            speak(self.client, language)
            with patch('contracts.paper.Paragraph', side_effect=Paragraph) as paragraph:
                self.client.get(reverse('contracts:pdf', args=[contract.public_token]))
                calls.append([call.args[0] for call in paragraph.call_args_list])
            page = self.detail(contract).content.decode()
            paper = re.search(r'<article class="paper".*?</article>', page, re.S)[0]
            pages.append(re.sub(r'alt="[^"]*"', '', paper))
            word = Document(BytesIO(self.client.get(reverse('contracts:docx', args=[contract.public_token])).content))
            files.append([p.text for p in word.paragraphs] + [c.text for t in word.tables for r in t.rows for c in r.cells])
        self.assertGreater(len(calls[0]), 20)
        self.assertGreater(len(files[0]), 20)
        for texts in (calls, pages, files):
            self.assertEqual(texts[0], texts[1])
            self.assertEqual(texts[0], texts[2])
