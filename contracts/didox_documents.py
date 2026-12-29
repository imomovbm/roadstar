"""
Contracts in Didox (https://api-docs.didox.uz/ru/integrators-documents).

Staff change a contract until it is final and then send it to Didox with a button; saving never does that. What
Didox gets is the PDF of this site as "a document of any kind": it stays inside Didox and does not go to soliq.uz.

* The site makes a draft. The client gets it only when the organisation signs it with its E-IMZO key: on didox.uz, or
  on the contract page when the site key of E-IMZO is entered, see to_sign() and static/roadstar/js/eimzo.js.
* From then on the text here cannot change, see is_locked(). A draft can still be replaced or deleted.
* Didox does not tell the site about signatures. The site asks after visits to any page, at most every five
  minutes and only for organisations with a document that can still change. It needs no cron job.

All of it is hidden and nothing is asked until the partner token is entered and the organisation has a Didox
account, see account_for() in users/didox.py. How signing in works is there too.
"""
import base64
import json
import logging
import re
import threading
import time
from contextlib import contextmanager, suppress
from datetime import timedelta
from hashlib import sha256
from urllib.parse import urlencode

from django.conf import settings
from django.db import connection
from django.db.models import Min, Q
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy as _, gettext_noop

from users.didox import DidoxError, NoAnswer, account_for, call, read
from users.models import Department
from . import activity
from .models import ContractNew, DidoxDocument
from .utils import contract_fingerprint, generate_contract_pdf

logger = logging.getLogger(__name__)

ANY_DOCUMENT = '000'  # Didox's type for a ready PDF
CONTRACT = 3          # and its subtype
UPLOAD_TIMEOUT = (3, 25)
BUSY = timedelta(minutes=2)            # longer than sending can take
CHECK_EVERY = timedelta(minutes=5)     # documents that wait for somebody
CHECK_SIGNED_EVERY = timedelta(hours=6)  # signed ones can only be cancelled
PAGE = 100
NO_DRAFT = gettext_noop("Imzolanadigan qoralama yo'q. Didoxdagi holatini tekshiring.")
CHANGED = gettext_noop("Shartnoma yoki uning qoralamasi hozirgina o'zgardi. Sahifani yangilab, qaytadan imzolang.")
NOT_DELETED = gettext_noop("Didoxdagi qoralama o'chirilmadi: u endi qoralama emas. Hozirgi holatini tekshiring.")


# --------------------------------------------------------------------------
# What the pages show
# --------------------------------------------------------------------------

def document_of(contract):
    """The contract in Didox, or None if it was never sent."""
    return getattr(contract, 'didox', None)


def card(contract):
    """What the contract page shows about Didox. None: nothing at all."""
    document, account = document_of(contract), account_for(contract.partner)
    on = account is not None
    known = document is not None and bool(document.status)
    may_send = on and contract.status == ContractNew.OPEN and (
        not known or document.status == DidoxDocument.DRAFT or document.status in DidoxDocument.FINAL)
    if not known and not may_send:
        return None
    problems = missing(contract) if may_send else []
    with_client = known and document.status in DidoxDocument.WITH_CLIENT
    # Also when the client has it: somebody can change the contract here and then sign the old draft on didox.uz.
    is_changed = (on and contract.status == ContractNew.OPEN and (with_client or known and document.status == DidoxDocument.DRAFT)
                  and document.fingerprint != fingerprint(contract))
    return {
        'document': document, 'status': document.status if document else '', 'on': on, 'missing': problems,
        'may_send': may_send and not problems,
        'is_changed': is_changed, 'is_locked': on and with_client,
        # The site key of E-IMZO when the draft can be signed on this page, otherwise ''.
        'eimzo_key': account.eimzo_key if may_send and not is_changed and known and document.status == DidoxDocument.DRAFT else '',
    }


def is_locked(contract):
    """
    The client has this text in Didox. Changing it here would make two different contracts with one number.
    Without a Didox account the site cannot see when that ends, so it works as it did before Didox.
    """
    document = document_of(contract)
    return bool(document and document.status in DidoxDocument.WITH_CLIENT and account_for(contract.partner))


def _sides(contract):
    """The organisation and the client as Didox wants them: [(number, name, address), ...]"""
    seller, company, person = contract.partner, contract.client_company, contract.client_person
    if company:
        number = company.pinfl_number_if_yatt or company.tin_number
    else:
        number = person and (person.pinfl or person.tin_number)
    client = company or person
    sides = (
        (seller and seller.tin_number, seller and seller.department_name, seller and seller.address),
        (number, client and client.client_name, client and client.address),
    )
    return [(re.sub(r'\s', '', number or ''), ' '.join((name or '').split()), ' '.join((address or '').split()))
            for number, name, address in sides]


def missing(contract):
    """What has to be filled in before Didox can take the contract."""
    names = ((_("tashkilotning INN raqami"), _("tashkilotning nomi"), _("tashkilotning manzili")),
             (_("mijozning INN yoki JSHSHIR raqami"), _("mijozning nomi"), _("mijozning manzili")))
    problems = []
    for (number, name, address), titles in zip(_sides(contract), names):
        is_number = re.fullmatch(r'[0-9]{9}|[0-9]{14}', number)
        problems += [title for title, good in zip(titles, (is_number, name, address)) if not good]
    return problems


def _details(contract):
    """Everything about the document except the PDF itself."""
    (seller_number, seller, seller_address), (number, client, address) = _sides(contract)
    return {
        'Document': {
            'DocumentNo': contract.code or '', 'DocumentDate': contract.created_date.isoformat(),
            'DocumentName': f"Олди-сотди шартномаси №{contract.code}",
        },
        'Subtype': CONTRACT,
        'ContractDoc': {'ContractNo': '', 'ContractDate': ''},
        'SellerTin': seller_number,
        'Seller': {'Name': seller, 'Address': seller_address, 'BranchCode': '', 'BranchName': ''},
        'BuyerTin': number,
        'Buyer': {'Name': client, 'Address': address, 'BranchCode': '', 'BranchName': ''},
    }


def fingerprint(contract):
    """Differs from the one of the document when the contract was changed after it was sent."""
    return sha256(f'{json.dumps(_details(contract), sort_keys=True)}{contract_fingerprint(contract.pk)}'.encode()).hexdigest()


# --------------------------------------------------------------------------
# What the buttons do. They raise DidoxError with a text for the user.
# --------------------------------------------------------------------------

def _account(contract):
    account = account_for(contract.partner)
    if account is None:
        raise DidoxError(gettext_noop("Bu tashkilot uchun Didox yoqilmagan."))
    return account


def send(contract, user):
    """Make a draft in Didox from the contract as it is now. An earlier draft is replaced."""
    account = _account(contract)
    problems = missing(contract)
    if problems:
        raise DidoxError(gettext("Didoxga yuborish uchun avval to'ldiring: %(names)s.") % {
            'names': ', '.join(str(name) for name in problems)})
    if not contract.is_public:
        contract.make_public()  # the QR code is a part of the PDF
    document, _created = DidoxDocument.objects.get_or_create(contract=contract)
    with _alone(document):
        if document.status == DidoxDocument.DRAFT:
            _delete_draft(account, document)
        elif document.status and document.status not in DidoxDocument.FINAL:
            raise DidoxError(gettext_noop("Shartnoma allaqachon Didoxda. Yangidan yuborish uchun avval uni didox.uz da bekor qiling."))
        mark = fingerprint(contract)  # before the PDF, so that a change in between is noticed
        pdf = base64.b64encode(generate_contract_pdf(contract.pk).getvalue()).decode()
        try:
            response = call(account, f'/v1/documents/{ANY_DOCUMENT}/create/uz', timeout=UPLOAD_TIMEOUT,
                            data={'data': _details(contract), 'document': f'data:application/pdf;base64,{pdf}'})
        except NoAnswer:
            raise DidoxError(gettext_noop(
                "Didox javob bermadi. Qoralama baribir yaratilgan bo'lishi mumkin: qayta yuborishdan oldin "
                "didox.uz dagi qoralamalarni tekshiring.")) from None
        answer = _answer(response)
        doc_id = answer.get('_id') or _part(answer, 'data').get('_id')
        if not isinstance(doc_id, str) or not re.fullmatch(r'[0-9A-Za-z-]{8,64}', doc_id):
            raise DidoxError(gettext_noop("Didox javobini o'qib bo'lmadi (kod %(status)s).") % {'status': response.status_code})
        document.doc_id, document.fingerprint, document.sent_by, document.sent_at = doc_id, mark, user, timezone.now()
        document.checked_at = document.tried_at = document.sent_at
        document.save(update_fields=['doc_id', 'fingerprint', 'sent_by', 'sent_at', 'checked_at', 'tried_at'])
        _set_status(document, DidoxDocument.DRAFT)
    return document


def to_sign(contract):
    """What the key of the signer has to sign: the draft as Didox keeps it."""
    account, document = _account(contract), document_of(contract)
    if document is None:
        raise DidoxError(NO_DRAFT)
    with _alone(document):
        _must_be_ready(account, document)
        data = _part(_answer(call(account, f'/v1/documents/{document.doc_id}?owner=1')), 'data')
        status = _status(_part(data, 'document'))
        if status not in (None, DidoxDocument.DRAFT):
            _set_status(document, status, _part(data, 'document').get('status_comment'))
            raise DidoxError(NO_DRAFT)
        content = _part(data, 'json')
        if not content:
            raise DidoxError(gettext_noop("Didox imzolanadigan hujjatni bermadi. Keyinroq qayta urinib ko'ring."))
    return {'document': document.doc_id, 'content': content}


def sign(contract, doc_id, pkcs7, signature):
    """
    Pass the signature on to Didox, which then sends the contract to the client. `pkcs7` and `signature` come from the
    E-IMZO program on the computer of the signer: the key itself and its password never reach this site.
    """
    account, document = _account(contract), document_of(contract)
    if document is None:
        raise DidoxError(NO_DRAFT)
    with _alone(document):
        _must_be_ready(account, document)
        if document.doc_id != doc_id:  # somebody replaced the draft while the password was typed
            raise DidoxError(CHANGED)
        stamped = _answer(call(account, '/v1/dsvs/timestamp', timeout=UPLOAD_TIMEOUT,
                               data={'pkcs7': pkcs7, 'signatureHex': signature})).get('timeStampTokenB64')
        if not stamped or not isinstance(stamped, str):
            raise DidoxError(gettext_noop("Didox imzo vaqtini tasdiqlamadi. Qaytadan imzolab ko'ring."))
        try:
            _answer(call(account, f'/v1/documents/{doc_id}/sign', data={'signature': stamped}, timeout=UPLOAD_TIMEOUT))
        except DidoxError as error:
            # It can be signed all the same, for example when the answer got lost on its way.
            with suppress(DidoxError):
                _refresh(account, document)
            if document.status in DidoxDocument.WITH_CLIENT:
                return
            if isinstance(error, NoAnswer):
                raise DidoxError(gettext_noop(
                    "Didox javob bermadi. Imzo baribir qabul qilingan bo'lishi mumkin: birozdan keyin holatini tekshiring.")) from None
            raise
        # Not asked again now: Didox may need a moment, and "draft" would invite to sign twice.
        document.checked_at = document.tried_at = timezone.now()
        document.save(update_fields=['checked_at', 'tried_at'])
        _set_status(document, DidoxDocument.WAITING)


def _must_be_ready(account, document):
    """What is signed has to be the contract as it is here now."""
    contract = ContractNew.objects.select_related(
        'partner', 'client_company', 'client_person').get(pk=document.contract_id)
    if not account.eimzo_key:
        raise DidoxError(gettext_noop("Saytda imzolash yoqilmagan. Shartnomani didox.uz da imzolang."))
    if document.status != DidoxDocument.DRAFT or contract.status != ContractNew.OPEN:
        raise DidoxError(NO_DRAFT)
    if document.fingerprint != fingerprint(contract):
        raise DidoxError(CHANGED)


def delete_draft(contract):
    account, document = _account(contract), document_of(contract)
    if document is None:
        raise DidoxError(NOT_DELETED)
    with _alone(document):
        if document.status != DidoxDocument.DRAFT:
            raise DidoxError(NOT_DELETED)
        _delete_draft(account, document)


def refresh(contract):
    """Ask Didox about this document now."""
    account, document = _account(contract), document_of(contract)
    if document is not None and document.doc_id:
        with _alone(document):
            _refresh(account, document)
    return document


def pdf(contract):
    """The document as Didox prints it, with the signatures."""
    account, document = _account(contract), document_of(contract)
    response = call(account, f'/v1/documents/view/{document.doc_id}/pdf/uz', timeout=UPLOAD_TIMEOUT)
    if response.status_code != 200 or not response.content.startswith(b'%PDF'):
        raise DidoxError(gettext_noop("Didox hujjatning PDF faylini bermadi (kod %(status)s).") % {'status': response.status_code})
    return response.content


@contextmanager
def _alone(document):
    """
    One person at a time, without holding the database for as long as Didox needs. The document is
    read again, because another person may have changed it a moment ago. An error is kept for the page.
    """
    now = timezone.now()
    free = DidoxDocument.objects.filter(pk=document.pk).filter(Q(busy_until=None) | Q(busy_until__lt=now))
    if not free.update(busy_until=now + BUSY):
        raise DidoxError(gettext_noop("Bu shartnoma bo'yicha Didoxdan hozir javob kutilmoqda. Birozdan keyin qayta urinib ko'ring."))
    document.refresh_from_db()
    document.last_error = ''
    try:
        yield
    except DidoxError as error:
        document.last_error = str(error)[:500]
        raise
    finally:
        document.busy_until = None
        document.save(update_fields=['busy_until', 'last_error'])


def _delete_draft(account, document):
    """Didox refuses when it is no draft any more, for example because it was signed a minute ago."""
    response = call(account, f'/v1/documents/{document.doc_id}/delete/draft', data={})
    if response.status_code == 200:
        return _set_status(document, DidoxDocument.GONE)
    _refresh(account, document)
    if document.status not in DidoxDocument.FINAL:
        raise DidoxError(NOT_DELETED)


def _refresh(account, document):
    response = call(account, f'/v1/documents/{document.doc_id}?owner=1')
    if 400 <= response.status_code < 500 and document.status == DidoxDocument.DRAFT:
        return _set_status(document, DidoxDocument.GONE)  # somebody deleted it on didox.uz
    row = _part(_part(_answer(response), 'data'), 'document')
    status = _status(row)
    if status is None:
        raise DidoxError(gettext_noop("Didox javobini o'qib bo'lmadi (kod %(status)s).") % {'status': response.status_code})
    document.checked_at = timezone.now()
    document.save(update_fields=['checked_at'])
    _set_status(document, status, row.get('status_comment'))


def _set_status(document, status, comment=''):
    before = document.status
    document.status, document.comment = status, comment if isinstance(comment, str) else ''
    if status != before:
        document.changed_at = timezone.now()
        activity.record(document.contract, 'edit', [['didox', before or None, status]])
    # The number too: another request may have replaced the document since this one was read.
    DidoxDocument.objects.filter(pk=document.pk, doc_id=document.doc_id).update(
        status=document.status, comment=document.comment, changed_at=document.changed_at)


# --------------------------------------------------------------------------
# Reading the answers
# --------------------------------------------------------------------------

def _part(data, name):
    part = data.get(name) if isinstance(data, dict) else None
    return part if isinstance(part, dict) else {}


def _answer(response):
    """The JSON object of a good answer. A refusal raises Didox's own words."""
    data = None
    with suppress(DidoxError):
        data = read(response)
    if response.status_code == 200 and isinstance(data, dict):
        return data
    logger.warning("Didox refused a document (HTTP %s): %s", response.status_code, response.text[:500])
    if _part(_part(data, 'data'), 'context').get('offer') == 'required':
        raise DidoxError(gettext_noop("Avval tashkilot nomidan didox.uz ga kirib, Didox ofertasini imzolang. Bu bir marta kerak."))
    message = _part(data, 'data').get('message') or (data.get('message') if isinstance(data, dict) else None)
    if message and isinstance(message, str):
        raise DidoxError(f'Didox: {message}')
    raise DidoxError(gettext_noop("Didox hujjatni qabul qilmadi (kod %(status)s).") % {'status': response.status_code})


def _status(row):
    """One of ours for the number that Didox gives, or None if there is none."""
    code = str(row.get('doc_status', row.get('status', '')))
    return DidoxDocument.CODES.get(int(code), DidoxDocument.OTHER) if code.isdecimal() else None


# --------------------------------------------------------------------------
# Statuses in the background
# --------------------------------------------------------------------------

LIVE = (DidoxDocument.DRAFT, DidoxDocument.WAITING, DidoxDocument.OURS, DidoxDocument.OTHER)
_next_check = 0


def check_statuses(**kwargs):
    """Runs after each response has been sent (request_finished), but does something only every five minutes."""
    global _next_check
    now = time.monotonic()
    if settings.NOTIFICATIONS_BACKGROUND and now >= _next_check:
        _next_check = now + CHECK_EVERY.total_seconds()
        try:
            threading.Thread(target=_check_quietly, name='didox', daemon=True).start()
        except RuntimeError:  # the server is out of threads: a later visit tries again
            logger.exception("Could not start the Didox thread")


def _check_quietly():
    try:
        check_due()
    except Exception:
        logger.exception("The check of Didox documents stopped")
    finally:
        connection.close()


def check_due():
    """Ask Didox about the documents that have not been looked at for a while: one question for each organisation."""
    now = timezone.now()
    due = DidoxDocument.objects.filter(contract__deleted=False).filter(
        Q(status__in=LIVE, tried_at__lt=now - CHECK_EVERY)
        | Q(status=DidoxDocument.SIGNED, tried_at__lt=now - CHECK_SIGNED_EVERY))
    for department in Department.objects.filter(pk__in=list(due.values_list('contract__partner', flat=True).distinct())):
        account = account_for(department)
        if account is None:
            continue
        mine = DidoxDocument.objects.filter(contract__partner=department, status__in=[*LIVE, DidoxDocument.SIGNED])
        claimed = list(mine.filter(pk__in=due).values_list('pk', flat=True))
        # Another process may be doing the same: only one of the two updates finds these rows as they were.
        if not DidoxDocument.objects.filter(pk__in=claimed, tried_at__lt=now - CHECK_EVERY).update(tried_at=now):
            continue
        since = mine.aggregate(since=Min('checked_at'))['since'] or now
        try:
            rows = _changed_since(account, since - timedelta(days=1))  # a day more: their clock is not ours
        except DidoxError as error:
            logger.warning("Didox statuses of %s: %s", department.pk, error)
            continue
        documents = list(mine.select_related('contract'))
        for document in documents:
            row = rows.get(document.doc_id.upper())
            status = _status(row) if row else None
            if status and status != document.status:
                _set_status(document, status, row.get('status_comment'))
        DidoxDocument.objects.filter(
            pk__in=[document.pk for document in documents], sent_at__lt=now).update(checked_at=now, tried_at=now)


def _changed_since(account, moment):
    """{number: row} of the documents of this account that changed since then."""
    rows = {}
    for page in range(1, 51):
        query = urlencode({
            'page': page, 'limit': PAGE, 'owner': 1, 'doctype': ANY_DOCUMENT,
            'status': ','.join(str(code) for code in DidoxDocument.CODES),
            'dateFromUpdated': timezone.localtime(moment).date().isoformat(),
        }, safe=',')
        found = _answer(call(account, f'/v2/documents?{query}')).get('data')
        found = [row for row in found if isinstance(row, dict)] if isinstance(found, list) else []
        rows.update((str(row.get('doc_id', '')).upper(), row) for row in found)
        if len(found) < PAGE:
            break
    return rows
