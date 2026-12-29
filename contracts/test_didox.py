"""Contracts in Didox. PretendDidox answers the way https://api-docs.didox.uz/ru/integrators-documents describes."""
import base64
import json
import logging
from contextlib import contextmanager
from datetime import timedelta
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from users.models import Department, DidoxAccount, DidoxSettings, UserProfile
from . import didox_documents
from .models import ActivityLog, ContractNew, DidoxDocument
from .tests import Fixtures
from .utils import generate_contract_pdf

ORGANISATION, OTHER, WORKER = '300000000', '311111111', '31234567890123'
SITE_KEY = 'A7' * 64


def small(data):
    """Didox gives the names of its fields back in small letters."""
    return {key.lower(): small(value) for key, value in data.items()} if isinstance(data, dict) else data


def signature(content):
    """What E-IMZO makes in the browser: the signed text is inside."""
    return base64.b64encode(b'PKCS7' + json.dumps(content).encode()).decode()


class PretendDidox:
    """The part of Didox that the site uses. `documents` is what it holds: {number: {...}}"""

    def __init__(self):
        self.passwords = {ORGANISATION: 'sir', WORKER: 'xodim'}
        self.workplaces = {WORKER: [ORGANISATION, OTHER]}
        self.documents, self.calls, self.broken, self.has_offer = {}, [], {}, True

    @contextmanager
    def answering(self):
        with patch('requests.get', lambda url, **options: self.respond('GET', url, **options)), \
             patch('requests.post', lambda url, **options: self.respond('POST', url, **options)):
            yield self

    def respond(self, method, url, headers, timeout, json=None):
        parts = urlsplit(url)
        status, data = self.answer(method, parts.path, parse_qs(parts.query), headers, json)
        if status is None:
            raise requests.ReadTimeout
        is_file = isinstance(data, bytes)
        return Mock(status_code=status, content=data if is_file else b'{}', text=str(data),
                    json=Mock(side_effect=ValueError) if is_file else Mock(return_value=data))

    def answer(self, method, path, query, headers, data):
        steps = path.strip('/').split('/')
        self.calls.append((method, path))
        for part, answer in self.broken.items():
            if part in path:
                return answer
        if headers.get('Partner-Authorization') != 'hamkor':
            return 403, {'message': 'partner'}
        if steps[:2] == ['v1', 'auth']:
            if steps[2] == 'company':
                person = headers['user-key'].removeprefix('key-')
                return (200, {'token': f'key-{steps[3]}'}) if steps[3] in self.workplaces.get(person, ()) else (422, 'no')
            return (200, {'token': f'key-{steps[2]}'}) if self.passwords.get(steps[2]) == data['password'] else (422, 'Incorrect login')
        if not headers.get('user-key'):
            return 401, {}
        me = headers['user-key'].removeprefix('key-')
        if steps[1] == 'dsvs':
            return 200, {'timeStampTokenB64': base64.b64encode(b'TIME' + data['pkcs7'].encode()).decode(), 'success': True}
        if method == 'POST' and steps[3] == 'create':
            return self.create(me, steps[2], data)
        if steps[0] == 'v2':
            wanted = query['status'][0].split(',')
            rows = [row for row in self.documents.values() if row['owner'] == me and str(row['doc_status']) in wanted
                    and row['updated'].isoformat() >= query['dateFromUpdated'][0]]
            start = (int(query['page'][0]) - 1) * int(query['limit'][0])
            return 200, {'data': [{'doc_id': row['number'].upper(), 'doc_status': row['doc_status'], 'status_comment': row['comment']}
                                  for row in rows[start:start + int(query['limit'][0])]], 'total': len(rows)}
        number = steps[3] if steps[2] == 'view' else steps[2]
        row = self.documents.get(number)
        if row is None or row['owner'] != me:
            return 422, {'data': {'status': 'error', 'message': "Hujjat topilmadi", 'context': []}}
        if steps[2] == 'view':
            return 200, b'%PDF-1.7 imzolangan'
        if steps[3:] == ['delete', 'draft']:
            if row['doc_status'] != 0:
                return 422, {'data': {'status': 'error', 'message': 'Not a draft', 'context': []}}
            row['doc_status'] = 55
            return 200, {'data': True}
        if steps[3:] == ['sign']:
            return self.sign(row, data)
        return 200, {'data': {'json': small(row['body']), 'document': {'doc_status': row['doc_status'], 'status_comment': row['comment']}}}

    def create(self, me, kind, body):
        data, (start, pdf) = body['data'], body['document'].split(',')
        if data['SellerTin'] != me:
            return 403, {'data': {'status': 'error', 'message': 'no rights'}}
        needed = [data['Document']['DocumentNo'], data['Document']['DocumentDate'], data['BuyerTin'],
                  *(data[side][name] for side in ('Seller', 'Buyer') for name in ('Name', 'Address'))]
        if kind != '000' or not all(needed) or start != 'data:application/pdf;base64' or not base64.b64decode(pdf).startswith(b'%PDF'):
            return 422, {'status': 'error', 'message': 'Xato maydon', 'context': []}
        number = f'{len(self.documents) + 1:032x}'
        self.documents[number] = {
            'number': number, 'owner': me, 'doc_status': 0, 'comment': None, 'updated': timezone.localdate(), 'body': data, 'pdf': pdf}
        return 200, {'pending_document': {}, '_id': number, 'created_date': '2026-12-29 16:00:00'}

    def sign(self, row, body):
        stamped = base64.b64decode(body['signature'])
        content = base64.b64decode(stamped.removeprefix(b'TIME'))
        if row['doc_status'] != 0 or not stamped.startswith(b'TIME') or json.loads(content.removeprefix(b'PKCS7')) != small(row['body']):
            return 422, {'data': {'status': 'error', 'message': 'Imzo hujjatga mos emas', 'context': []}}
        if not self.has_offer:
            return 422, {'data': {'status': 'error', 'message': 'Оферта не подписана', 'context': {'offer': 'required'}}}
        row.update(doc_status=1, updated=timezone.localdate())
        return 200, {'data': True, 'warningDetails': None}

    @property
    def last(self):
        return list(self.documents.values())[-1]

    def move(self, status, comment=None):
        """Somebody signs, rejects or cancels the last document on didox.uz."""
        self.last.update(doc_status=status, comment=comment, updated=timezone.localdate())


class DidoxFixtures(Fixtures):
    def setUp(self):
        super().setUp()
        Department.objects.update(address='Buxoro')
        self.department.refresh_from_db()
        self.didox = PretendDidox()
        self.enterContext(self.didox.answering())
        self.main = DidoxSettings.objects.create(
            pk=DidoxSettings.PK, enabled=True, partner_token='hamkor', login=ORGANISATION, password='sir')

    def press(self, contract, button, **options):
        return self.client.post(reverse(f'contracts:didox_{button}', args=[contract.pk]), follow=True, **options)

    def document(self, contract):
        return DidoxDocument.objects.get(contract=contract)


class SendTests(DidoxFixtures, TestCase):
    def test_nothing_is_shown_without_a_token(self):
        contract = self.create()
        self.assertContains(self.detail(contract), 'Didoxga yuborish')
        self.assertContains(self.client.get(reverse('contracts:index')), 'name="didox"')
        for off in ({'enabled': False}, {'partner_token': ''}, {'login': OTHER}, None):
            DidoxSettings.objects.update(enabled=True, partner_token='hamkor', login=ORGANISATION)
            if off:
                DidoxSettings.objects.update(**off)
            else:
                DidoxSettings.objects.all().delete()
            with self.subTest(off):
                self.assertNotContains(self.detail(contract), 'idox.uz')
                self.assertNotContains(self.detail(contract), reverse('contracts:didox_send', args=[contract.pk]))
                self.assertNotContains(self.client.get(reverse('contracts:index')), 'name="didox"')
                self.assertContains(self.press(contract, 'send'), 'Bu tashkilot uchun Didox yoqilmagan.')
        self.assertEqual((self.didox.calls, DidoxDocument.objects.count()), ([], 0))

    def test_saving_a_contract_sends_nothing(self):
        contract = self.create()
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]), self.form(manager='Boshqa'))
        self.assertEqual(self.didox.calls, [])

    def test_send_makes_a_draft_with_the_pdf(self):
        contract = self.create(is_public='false')
        page = self.press(contract, 'send')
        contract.refresh_from_db()
        self.assertContains(page, 'Didoxga qoralama')
        self.assertContains(page, 'Imzolanmagan qoralama')
        body = self.didox.last['body']
        self.assertEqual(body['Document'], {
            'DocumentNo': '1', 'DocumentDate': contract.created_date.isoformat(), 'DocumentName': 'Олди-сотди шартномаси №1'})
        self.assertEqual((body['Subtype'], body['SellerTin'], body['BuyerTin']), (3, ORGANISATION, '123456789'))
        self.assertEqual((body['Buyer']['Name'], body['Buyer']['Address']), ('"A&B" <MCHJ>', 'Buxoro'))
        self.assertTrue(contract.is_public)  # with the QR code
        ours = generate_contract_pdf(contract.pk).getvalue()
        self.assertAlmostEqual(len(base64.b64decode(self.didox.last['pdf'])), len(ours), delta=200)
        document = self.document(contract)
        self.assertEqual((document.status, document.doc_id, document.sent_by, document.busy_until),
                         ('draft', self.didox.last['number'], self.user, None))
        entry = ActivityLog.objects.filter(object_id=contract.pk, changes__contains=[['didox', None, 'draft']]).get()
        self.assertEqual(entry.author, self.user)

    def test_number_of_each_kind_of_client(self):
        yatt = self.create('yatt', tin_number='', pinfl_number='12345678901234', passport_number='AA1234567')
        person = self.create('person', pinfl_number='22345678901234', passport_number='AA1234567')
        for contract, number in ((yatt, '12345678901234'), (person, '22345678901234')):
            self.press(contract, 'send')
            self.assertEqual(self.didox.last['body']['BuyerTin'], number)

    def test_missing_details_are_named_and_nothing_is_sent(self):
        contract = self.create(address='', tin_number='12')
        page = self.detail(contract)
        self.assertContains(page, 'mijozning INN yoki JSHSHIR raqami, mijozning manzili')
        self.assertNotContains(page, reverse('contracts:didox_send', args=[contract.pk]))
        self.assertContains(self.press(contract, 'send'), "avval to&#x27;ldiring: mijozning INN")
        self.assertEqual(self.didox.calls, [])

    def test_changed_contract_replaces_the_draft(self):
        contract = self.create()
        self.press(contract, 'send')
        self.assertNotContains(self.detail(contract), 'Qoralamani yangilash')
        self.client.post(reverse('contracts:edit_contract_company', args=[contract.pk]), self.form(**{'amount[]': ['3', '1']}))
        self.assertContains(self.detail(contract), 'Qoralamani yangilash')
        self.press(contract, 'send')
        self.assertEqual([row['doc_status'] for row in self.didox.documents.values()], [55, 0])
        self.assertEqual(self.document(contract).doc_id, self.didox.last['number'])
        self.assertNotContains(self.detail(contract), 'Qoralamani yangilash')

    def test_same_text_has_the_same_fingerprint_in_every_language(self):
        contract = self.create()
        self.press(contract, 'send')
        for language in ('ru', 'en', 'uz'):
            self.client.cookies['django_language'] = language
            self.assertFalse(self.detail(contract).context['didox']['is_changed'], language)

    def test_a_draft_signed_a_minute_ago_is_not_replaced(self):
        contract = self.create()
        self.press(contract, 'send')
        self.didox.move(1)
        page = self.press(contract, 'send')
        self.assertContains(page, 'u endi qoralama emas')
        self.assertContains(page, 'Mijoz imzosi kutilmoqda')
        self.assertEqual(len(self.didox.documents), 1)
        self.press(contract, 'send')
        self.assertEqual(len(self.didox.documents), 1)

    def test_a_draft_deleted_on_didox_is_made_again(self):
        contract = self.create()
        self.press(contract, 'send')
        self.didox.move(55)
        self.press(contract, 'send')
        self.assertEqual((len(self.didox.documents), self.document(contract).status), (2, 'draft'))

    def test_delete_the_draft(self):
        contract = self.create()
        self.press(contract, 'send')
        self.assertContains(self.press(contract, 'delete_draft'), 'Didoxdagi qoralama o&#x27;chirildi.')
        self.assertEqual((self.didox.last['doc_status'], self.document(contract).status), (55, 'gone'))
        self.assertContains(self.detail(contract), reverse('contracts:didox_send', args=[contract.pk]))
        self.assertContains(self.press(contract, 'delete_draft'), 'u endi qoralama emas')

    def test_errors_are_explained_and_kept_on_the_page(self):
        contract = self.create()
        logging.disable(logging.ERROR)
        self.addCleanup(logging.disable, logging.NOTSET)
        for answer, text in (((422, {'data': {'message': 'Manzil xato', 'status': 'error'}}), 'Didox: Manzil xato'),
                             ((422, {'message': 'Manzil xato'}), 'Didox: Manzil xato'),
                             ((422, ''), 'Didox hujjatni qabul qilmadi (kod 422).'), ((403, {}), 'ruxsat bermadi (kod 403)'),
                             ((500, ''), 'nosozlik (kod 500)'), ((200, []), '(kod 200)'), ((200, {}), '(kod 200)'),
                             ((None, None), 'Qoralama baribir yaratilgan bo&#x27;lishi mumkin')):
            self.didox.broken = {'/create/': answer}
            with self.subTest(answer):
                self.assertContains(self.press(contract, 'send'), text, count=2)  # the message and the card
                self.assertContains(self.detail(contract), text)
                self.assertEqual((self.document(contract).status, self.document(contract).busy_until), ('', None))
        self.didox.broken = {}
        self.press(contract, 'send')
        self.assertEqual((self.document(contract).status, self.document(contract).last_error), ('draft', ''))

    def test_second_click_waits(self):
        contract = self.create()
        DidoxDocument.objects.create(contract=contract, busy_until=timezone.now() + timedelta(minutes=1))
        self.assertContains(self.press(contract, 'send'), 'hozir javob kutilmoqda')
        self.assertEqual(self.didox.calls, [])
        DidoxDocument.objects.update(busy_until=timezone.now() - timedelta(minutes=1))  # that process died
        self.press(contract, 'send')
        self.assertEqual(self.document(contract).status, 'draft')

    def test_only_open_contracts_and_only_of_ones_own_organisation(self):
        contract = self.create()
        ContractNew.objects.update(done_deal=True)
        self.assertNotContains(self.detail(contract), 'id="didox"')
        self.assertContains(self.press(contract, 'send'), 'ochiq emas')
        ContractNew.objects.update(done_deal=False)
        other = Department.objects.create(tin_number=OTHER, category='1')
        self.user.userprofile.departments.add(other)
        for button in ('send', 'check', 'delete_draft'):
            self.assertEqual(self.press(contract, button).status_code, 404)
        self.assertEqual(self.client.get(reverse('contracts:didox_send', args=[contract.pk])).status_code, 405)
        self.client.logout()
        self.press(contract, 'send')
        self.assertEqual(self.didox.calls, [])


class SignTests(DidoxFixtures, TestCase):
    """The part of the server. The browser and E-IMZO: static/roadstar/js/eimzo.js"""
    BUTTON = 'data-eimzo'

    def setUp(self):
        super().setUp()
        DidoxSettings.objects.update(eimzo_key=SITE_KEY)
        self.contract = self.create()
        self.press(self.contract, 'send')

    def ask(self, step, **data):
        return self.client.post(reverse(f'contracts:didox_{step}', args=[self.contract.pk]), data)

    def sign(self, **changes):
        draft = self.ask('to_sign').json()
        data = {'document': draft['document'], 'pkcs7': signature(draft['content']), 'signature': 'ab' * 64, **changes}
        return self.ask('sign', **data)

    def page(self):
        return self.client.get(reverse('contracts:detail', args=[self.contract.pk]))

    def refused(self, response, reason):
        self.assertEqual(response.status_code, 422)
        self.assertIn(reason, response.json()['error'])
        self.assertEqual(self.didox.last['doc_status'], 0)

    def test_the_client_gets_the_signed_contract(self):
        self.assertContains(self.page(), self.BUTTON)
        self.assertEqual(self.sign().status_code, 200)
        self.assertEqual(self.didox.last['doc_status'], 1)
        self.assertEqual(self.document(self.contract).status, DidoxDocument.WAITING)
        page = self.page()
        self.assertContains(page, 'imzolandi, Didox uni mijozga yuboradi')
        self.assertNotContains(page, self.BUTTON)
        entry = ActivityLog.objects.filter(changes__contains=[['didox', 'draft', 'waiting']]).get()
        self.assertEqual((entry.author, entry.object_id), (self.user, self.contract.pk))
        self.assertTrue(didox_documents.is_locked(ContractNew.objects.get(pk=self.contract.pk)))

    def test_hidden_without_the_site_key(self):
        DidoxSettings.objects.update(eimzo_key='')
        page = self.page()
        self.assertNotContains(page, 'eimzo')
        self.assertContains(page, 'didox.uz da imzolash')
        self.refused(self.ask('to_sign'), 'Saytda imzolash yoqilmagan')

    def test_hidden_without_a_token(self):
        DidoxSettings.objects.update(enabled=False)
        self.assertNotContains(self.page(), 'eimzo')
        self.refused(self.ask('to_sign'), 'Didox yoqilmagan')

    def test_an_organisation_with_its_own_account_uses_the_same_site_key(self):
        DidoxSettings.objects.update(login=OTHER)
        DidoxAccount.objects.create(department=self.department, enabled=True, login=ORGANISATION, password='sir')
        self.assertContains(self.page(), SITE_KEY)
        self.assertEqual(self.sign().status_code, 200)

    def test_only_the_contract_as_it_is_now(self):
        draft = self.ask('to_sign').json()
        ContractNew.objects.filter(pk=self.contract.pk).update(code='77')
        self.assertNotContains(self.page(), self.BUTTON)
        self.refused(self.ask('to_sign'), "hozirgina o'zgardi")
        self.refused(self.ask('sign', document=draft['document'], pkcs7=signature(draft['content']), signature='ab' * 64), "hozirgina o'zgardi")

    def test_a_draft_replaced_while_the_password_was_typed(self):
        draft = self.ask('to_sign').json()
        didox_documents.send(self.contract, self.user)
        self.refused(self.ask('sign', document=draft['document'], pkcs7=signature(draft['content']), signature='ab' * 64), "hozirgina o'zgardi")

    def test_already_signed_on_didox(self):
        self.didox.move(1)
        self.assertIn("qoralama yo'q", self.ask('to_sign').json()['error'])
        self.assertEqual(self.document(self.contract).status, DidoxDocument.WAITING)

    def test_refusals_are_explained(self):
        self.refused(self.sign(pkcs7=signature({'boshqa': 'hujjat' * 20})), 'Didox: Imzo hujjatga mos emas')
        self.didox.has_offer = False
        self.refused(self.sign(), 'ofertasini imzolang')
        self.didox.broken = {'timestamp': (200, {'success': False})}
        self.refused(self.sign(), 'imzo vaqtini tasdiqlamadi')
        self.refused(self.sign(pkcs7='<b>'), "E-IMZO javobini o'qib bo'lmadi")
        self.refused(self.sign(signature=''), "E-IMZO javobini o'qib bo'lmadi")
        self.assertContains(self.page(), self.BUTTON)

    def test_an_answer_that_got_lost(self):
        self.didox.broken = {'/sign': (None, None)}
        self.refused(self.sign(), "baribir qabul qilingan bo'lishi mumkin")
        real = self.didox.sign

        def signed_but_lost(row, body):
            real(row, body)
            return 503, {}
        self.didox.broken, self.didox.sign = {}, signed_but_lost
        self.assertEqual(self.sign().status_code, 200)
        self.assertEqual(self.document(self.contract).status, DidoxDocument.WAITING)

    def test_only_of_ones_own_organisation(self):
        self.user.userprofile.departments.add(Department.objects.create(tin_number=OTHER, category='1'))
        for step in ('to_sign', 'sign'):
            self.assertEqual(self.ask(step).status_code, 404)
        self.client.logout()
        self.assertEqual(self.ask('sign').status_code, 302)
        self.assertEqual(self.client.get(reverse('contracts:didox_sign', args=[self.contract.pk])).status_code, 405)

    def test_didox_is_not_asked_again_at_once(self):
        """It may need a moment, and "draft" would invite to sign twice."""
        self.sign()
        self.didox.calls.clear()
        didox_documents.check_due()
        self.assertEqual(self.didox.calls, [])


class StatusTests(DidoxFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contract = self.create()
        self.press(self.contract, 'send')

    def refused(self):
        """The pages that change the contract, and whether each of them refuses."""
        edit = reverse('contracts:edit_contract_company', args=[self.contract.pk])
        yield self.client.post(edit, self.form(manager='Yangi'))
        yield self.client.get(reverse('contracts:context', args=[self.contract.pk]))
        yield self.client.post(reverse('contracts:context', args=[self.contract.pk]), {})
        yield self.client.post(reverse('contracts:delete', args=[self.contract.pk]))

    def test_the_text_is_locked_while_the_client_has_it(self):
        for status in (1, 3):
            self.didox.move(status)
            page = self.press(self.contract, 'check')
            self.assertNotContains(page, reverse('contracts:context', args=[self.contract.pk]))
            self.assertNotContains(page, reverse('contracts:delete', args=[self.contract.pk]))
            for response in self.refused():
                self.assertRedirects(response, reverse('contracts:detail', args=[self.contract.pk]), fetch_redirect_response=False)
        self.contract.refresh_from_db()
        self.assertEqual((self.contract.manager, self.contract.deleted), ('Menejer', False))

        DidoxSettings.objects.update(enabled=False)  # then the site works as it did before Didox
        page = self.detail(self.contract)
        self.assertContains(page, 'Ikki tomon imzoladi')
        self.assertContains(page, 'bu holat yangilanmaydi')
        self.assertContains(page, reverse('contracts:context', args=[self.contract.pk]))
        self.assertEqual(self.client.get(reverse('contracts:context', args=[self.contract.pk])).status_code, 200)

    def test_an_old_draft_signed_by_mistake_is_noticed(self):
        self.client.post(reverse('contracts:edit_contract_company', args=[self.contract.pk]), self.form(**{'amount[]': ['3', '1']}))
        for status in (1, 3):
            self.didox.move(status)
            self.assertContains(self.press(self.contract, 'check'), 'Didoxdagi matn bu yerdagidan farq qiladi')

    def test_rejected_contract_can_be_corrected_and_sent_again(self):
        self.didox.move(4, 'Narx noto‘g‘ri')
        page = self.press(self.contract, 'check')
        self.assertContains(page, 'Narx noto‘g‘ri')
        self.assertContains(page, 'Didoxga yangidan yuborish')
        self.client.post(reverse('contracts:edit_contract_company', args=[self.contract.pk]), self.form(manager='Yangi'))
        self.press(self.contract, 'send')
        document = self.document(self.contract)
        self.assertEqual((len(self.didox.documents), document.status, document.comment), (2, 'draft', ''))

    def test_signed_document_can_be_downloaded(self):
        url = reverse('contracts:didox_pdf', args=[self.contract.pk])
        self.assertEqual(self.client.get(url).status_code, 404)  # only a draft
        self.didox.move(3)
        self.assertContains(self.press(self.contract, 'check'), url)
        response = self.client.get(url)
        self.assertEqual((response.content, response['Content-Type']), (b'%PDF-1.7 imzolangan', 'application/pdf'))
        self.assertIn('(Didox).pdf', response['Content-Disposition'])
        self.didox.broken = {'/view/': (422, 'Для вас такого документа не существует')}
        self.assertContains(self.client.get(url, follow=True), 'PDF faylini bermadi (kod 422)')

    def test_deleting_a_contract_removes_its_draft(self):
        self.client.post(reverse('contracts:delete', args=[self.contract.pk]))
        self.assertEqual((self.didox.last['doc_status'], self.document(self.contract).status), (55, 'gone'))

    def test_contract_is_deleted_even_when_didox_is_down(self):
        self.didox.broken = {'/delete/': (500, '')}
        page = self.client.post(reverse('contracts:delete', args=[self.contract.pk]), follow=True)
        self.assertContains(page, 'qoralamasi Didoxda qoldi')
        self.contract.refresh_from_db()
        self.assertTrue(self.contract.deleted)

    def test_cancelled_here_but_still_signed_in_didox(self):
        self.didox.move(3)
        self.press(self.contract, 'check')
        ContractNew.objects.update(done_deal=True, canceled=True)
        self.assertContains(self.detail(self.contract), 'Didoxda esa hali amalda')

    def test_unknown_status_is_not_guessed(self):
        self.didox.move(40)
        self.assertContains(self.press(self.contract, 'check'), 'Holatini didox.uz da')
        self.press(self.contract, 'send')
        self.assertEqual(len(self.didox.documents), 1)

    def test_list_filter_and_excel(self):
        never = self.create(tin_number='123456780')
        self.didox.move(1)
        self.press(self.contract, 'check')
        for key, expected in (('waiting', [self.contract]), ('none', [never]), ('signed', []), ('ours', []), ('ended', []),
                              ('', [never, self.contract]), ('xato', [never, self.contract])):
            page = self.client.get(reverse('contracts:index'), {'didox': key})
            self.assertEqual(list(page.context['page']), expected, key)
        self.assertContains(page, 'Didox: mijoz imzosi kutilmoqda')
        response = self.client.get(reverse('contracts:index'), {'export': 'xlsx'})
        rows = list(load_workbook(BytesIO(b''.join(response) if response.streaming else response.content)).active.values)
        self.assertEqual([row[-1] for row in rows[:3]], ['Didox', None, 'mijoz imzosi kutilmoqda'])
        DidoxSettings.objects.update(enabled=False)
        page = self.client.get(reverse('contracts:index'), {'didox': 'waiting'})
        self.assertEqual(len(page.context['page']), 2)
        self.assertNotContains(page, 'Didox')


class BackgroundTests(DidoxFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.contracts = [self.create(tin_number=f'12345678{number}') for number in range(3)]
        for contract in self.contracts:
            self.press(contract, 'send')
        self.numbers = list(self.didox.documents)
        self.later(minutes=6)

    def later(self, **time):
        """As if this much time had passed."""
        for document in DidoxDocument.objects.all():
            for name in ('sent_at', 'checked_at', 'tried_at'):
                setattr(document, name, getattr(document, name) - timedelta(**time))
            document.save()
        self.didox.calls.clear()

    def statuses(self):
        return list(DidoxDocument.objects.order_by('contract').values_list('status', flat=True))

    def test_one_question_brings_all_changes(self):
        for number, status in zip(self.numbers, (1, 4)):
            self.didox.documents[number].update(doc_status=status, comment='Sabab' if status == 4 else None)
        didox_documents.check_due()
        self.assertEqual(self.statuses(), ['waiting', 'rejected', 'draft'])
        self.assertEqual(self.document(self.contracts[1]).comment, 'Sabab')
        self.assertEqual(self.didox.calls, [('GET', '/v2/documents')])
        entry = ActivityLog.objects.filter(changes__contains=[['didox', 'draft', 'waiting']]).get()
        self.assertEqual((entry.author, entry.object_id), (None, self.contracts[0].pk))
        didox_documents.check_due()  # not again within five minutes
        self.assertEqual(len(self.didox.calls), 1)

    def test_signed_documents_are_looked_at_less_often(self):
        for row in self.didox.documents.values():
            row['doc_status'] = 3
        didox_documents.check_due()
        self.later(hours=1)
        didox_documents.check_due()
        self.assertEqual(self.didox.calls, [])
        self.didox.documents[self.numbers[0]]['doc_status'] = 5
        self.later(hours=6)
        didox_documents.check_due()
        self.assertEqual(self.statuses(), ['canceled', 'signed', 'signed'])

    def test_a_long_list_comes_in_pages(self):
        for row in self.didox.documents.values():
            row['doc_status'] = 1
        with patch.object(didox_documents, 'PAGE', 2):
            didox_documents.check_due()
        self.assertEqual((self.statuses(), len(self.didox.calls)), (['waiting'] * 3, 2))

    def test_nothing_is_missed_after_didox_was_down(self):
        self.didox.broken = {'/v2/': (500, '')}
        for _day in range(4):
            self.later(days=1)
            with self.assertLogs('contracts.didox_documents', 'WARNING'):
                didox_documents.check_due()
        self.didox.broken = {}
        self.didox.documents[self.numbers[0]].update(doc_status=3, updated=timezone.localdate() - timedelta(days=4))
        self.later(minutes=6)
        didox_documents.check_due()
        self.assertEqual(self.statuses(), ['signed', 'draft', 'draft'])

    def test_nothing_is_asked_while_didox_is_off(self):
        DidoxSettings.objects.update(enabled=False)
        didox_documents.check_due()
        self.assertEqual(self.didox.calls, [])

    def test_visits_start_it_at_most_every_five_minutes(self):
        self.later(minutes=6)
        with patch.object(didox_documents, '_next_check', 0), patch('contracts.didox_documents.background.start') as start:
            self.client.get(reverse('contracts:index'))
            start.assert_not_called()  # NOTIFICATIONS_BACKGROUND=False: a test copy asks nothing by itself
            with override_settings(NOTIFICATIONS_BACKGROUND=True):
                didox_documents.check_statuses()
                didox_documents.check_statuses()
        start.assert_called_once_with('didox_statuses')

    def test_visits_start_nothing_when_no_document_is_due(self):
        DidoxDocument.objects.update(tried_at=timezone.now())
        with patch.object(didox_documents, '_next_check', 0), patch('contracts.didox_documents.background.start') as start, \
             override_settings(NOTIFICATIONS_BACKGROUND=True):
            didox_documents.check_statuses()
        start.assert_not_called()


class AccountTests(DidoxFixtures, TestCase):
    """Each organisation signs in to Didox itself."""

    def setUp(self):
        super().setUp()
        self.boss = User.objects.create_superuser('boss')
        UserProfile.objects.create(user=self.boss, role='superadmin', department=self.department)
        self.other = Department.objects.create(tin_number=OTHER, department_name='Ikkinchi', address='Buxoro', category='1')
        self.client.force_login(self.boss)
        self.url = reverse('users:didox_account', args=[self.other.pk])

    def connect(self, **data):
        return self.client.post(self.url, {'action': 'on', 'login': OTHER, 'password': 'ikki', **data}, follow=True)

    def send_for_the_other(self):
        UserProfile.objects.update(department=self.other)
        contract = self.create()
        self.assertEqual(contract.partner, self.other)
        return contract, self.press(contract, 'send')

    def test_the_site_key(self):
        def save(key):
            return self.client.post(reverse('users:didox'), {'action': 'eimzo', 'eimzo_key': key}, follow=True)

        self.didox.calls.clear()
        self.assertContains(save('bu kalit emas'), "sayt kalitiga o")
        self.assertEqual(DidoxSettings.objects.get().eimzo_key, '')
        self.assertContains(save(f' {SITE_KEY} '), "saytning o&#x27;zida imzolash mumkin")
        saved = DidoxSettings.objects.get()
        self.assertEqual((saved.eimzo_key, saved.partner_token, saved.password, saved.enabled), (SITE_KEY, 'hamkor', 'sir', True))
        self.assertEqual(self.didox.calls, [])  # no login
        self.assertNotIn(SITE_KEY, str(list(ActivityLog.objects.values_list('changes', flat=True))))
        self.assertContains(save(''), "Saytda imzolash o&#x27;chirildi")
        self.assertEqual(DidoxSettings.objects.get().eimzo_key, '')
        DidoxSettings.objects.update(enabled=False)
        self.assertNotContains(save(SITE_KEY), 'API-KEY')
        self.assertEqual(DidoxSettings.objects.get().eimzo_key, '')

    def test_the_list_shows_who_can_send(self):
        page = self.client.get(reverse('users:didox'))
        self.assertContains(page, 'yuqoridagi hisob orqali', count=1)
        self.assertContains(page, 'Ulanmagan', count=1)
        self.assertContains(page, self.url)
        DidoxSettings.objects.update(enabled=False)
        self.assertNotContains(self.client.get(reverse('users:didox')), self.url)
        self.assertRedirects(self.client.get(self.url), reverse('users:didox'))

    def test_only_for_the_top_admin(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.connect().status_code, 403)

    def test_an_organisation_with_its_own_password(self):
        self.didox.passwords[OTHER] = 'ikki'
        self.assertContains(self.connect(), 'Didoxga yuborish mumkin')
        self.assertNotContains(self.client.get(self.url), 'ikki"')
        contract, _page = self.send_for_the_other()
        self.assertEqual((self.didox.last['owner'], self.document(contract).status), (OTHER, 'draft'))
        self.client.post(self.url, {'action': 'off'})
        self.assertNotContains(self.detail(contract), reverse('contracts:didox_check', args=[contract.pk]))

    def test_a_worker_signs_in_for_the_organisation(self):
        self.connect(login=WORKER, password='xodim')
        self.assertIn(('POST', f'/v1/auth/company/{OTHER}/login/ru'), self.didox.calls)
        contract, _page = self.send_for_the_other()
        self.assertEqual((self.didox.last['owner'], self.document(contract).status), (OTHER, 'draft'))

    def test_a_worker_of_another_organisation_is_refused(self):
        self.didox.workplaces = {}
        with self.assertLogs('users.didox', 'ERROR'):
            self.assertContains(self.connect(login=WORKER, password='xodim'), 'tashkilot nomidan ishlay olmaydi (kod 422)')
        self.assertFalse(DidoxAccount.objects.get().enabled)

    def test_number_of_another_organisation(self):
        self.assertContains(self.connect(login=ORGANISATION), 'Bu boshqa tashkilotning INN raqami')
        self.assertEqual((self.didox.calls, DidoxAccount.objects.count()), ([], 0))

    def test_wrong_password_is_sent_once(self):
        third = Department.objects.create(tin_number='322222222', category='1')
        for department in (self.other, third):  # the same worker for two organisations, and the password has changed
            DidoxAccount.objects.create(department=department, enabled=True, login=WORKER, password='eski')
        with self.assertLogs('users.didox', 'ERROR'):
            contract, _page = self.send_for_the_other()
        self.press(contract, 'send')
        self.assertEqual(self.didox.calls, [('POST', f'/v1/auth/{WORKER}/password/ru')])
        self.assertEqual(set(DidoxAccount.objects.values_list('enabled', 'password')), {(False, '')})
        self.assertTrue(DidoxSettings.objects.get().enabled)
        self.assertContains(self.client.get(self.url), 'ruxsat bermadi (kod 422)')
        entry = ActivityLog.objects.filter(content_type__model='didoxaccount', event='edit').first()
        self.assertNotIn('eski', str(entry.changes))
