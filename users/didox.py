"""
The Didox partner API: signing in, and client details (https://api-docs.didox.uz/ru/integrators-utils).

Didox adds what soliq.uz lacks: the bank account, the MFO and the bank's name. Contracts are sent
through it too, see contracts/didox_documents.py.
It is optional: the top admin turns it on at /users/didox, and until then nothing here is called.

Didox blocks an account for good after 25 wrong passwords. So a refused password is sent
once: Didox is turned off, and only the admin can turn it on again.
"""
import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_noop

from .models import DidoxAccount, DidoxSettings

logger = logging.getLogger(__name__)

TIMEOUT = (3, 5)
TOKEN_LIFE = timedelta(minutes=350)   # Didox ends a login after 360 minutes
BANKS_LIFE = timedelta(days=7)
NO_ANSWER = gettext_noop("Didox javob bermadi. Keyinroq qayta urinib ko'ring.")
OUT_OF_ORDER = gettext_noop("Didox xizmatida nosozlik (kod %(status)s). Keyinroq qayta urinib ko'ring.")


class DidoxError(Exception):
    """
    Didox could not be asked. The text is for the admin and the log, not for the operator.
    It is Uzbek, because it is also saved: translate_stored() shows it in the admin's language.
    """


class NoAnswer(DidoxError):
    """No connection, or it ended early. Didox may have done what it was asked."""


def account():
    """The settings when Didox is turned on, otherwise None."""
    return DidoxSettings.objects.filter(pk=DidoxSettings.PK, enabled=True).first()


def account_for(department):
    """
    The account that sends the contracts of this organisation: its own one, or the main one when
    that belongs to it. None without a partner token or an account: then the site shows nothing about sending.
    """
    main = account() if department else None
    if main is None or not main.partner_token:
        return None
    own = DidoxAccount.objects.filter(department=department, enabled=True).first()
    if own:
        own.partner_token, own.eimzo_key, own.department = main.partner_token, main.eimzo_key, department
        return own
    return main if main.login == department.tin_number else None


def fetch(account, number):
    """The untranslated Didox answer about an INN or JSHSHIR, or None if there is none."""
    response = call(account, f'/v1/utils/info/{number}')
    if 400 <= response.status_code < 500:
        return None
    data = read(response)
    return data if isinstance(data, dict) and data.get('name') else None


def lookup(account, number):
    """Our form fields for an INN or JSHSHIR, or None if Didox does not know it."""
    data = fetch(account, number)
    if data is None:
        return None
    mfo = _text(data.get('mfo'))
    return {
        'tin_number': _text(data.get('tin')),
        'client_name': _text(data.get('name')),
        'address': _text(data.get('address')),
        'account_number': _text(data.get('account')),
        'mfo': mfo,
        'bank_address': bank_name(account, mfo),
        'head_of_company': _text(data.get('director')),
    }


def bank_name(account, mfo):
    """The bank's name, or '' when it is unknown. Never fails: it is only a convenience."""
    if not mfo:
        return ''
    if not account.banks or not account.banks_at or account.banks_at < timezone.now() - BANKS_LIFE:
        try:
            rows = read(call(account, '/v1/banks/all'))
            banks = {_text(row.get('bankId')): _text(row.get('name')) for row in rows}
        except (DidoxError, AttributeError, TypeError) as error:
            logger.warning("Didox bank list: %s", error)
        else:
            _save(account, banks=banks, banks_at=timezone.now())
    return account.banks.get(mfo, '')


def login(account):
    """Get a new user token. A refusal turns this account off."""
    now = timezone.now()
    # One attempt at a time, whatever the number of processes. This is written before
    # the password is sent, so an attempt can never be repeated unnoticed.
    may_try = type(account).objects.filter(pk=account.pk, enabled=True).filter(Q(retry_at=None) | Q(retry_at__lte=now))
    if not may_try.update(retry_at=now + timedelta(minutes=1)):
        raise DidoxError(gettext_noop("Didox hozircha kutishni so'ragan. Birozdan keyin qayta urinib ko'ring."))

    token, status = _ask_token(account, f'/v1/auth/{account.login}/password/ru', {'password': account.password})
    if not token:
        if status == 429:
            _save(account, retry_at=now + timedelta(hours=1), last_error=gettext_noop(
                "Didox juda ko'p urinish deb javob berdi (kod %(status)s).") % {'status': status})
            raise DidoxError(account.last_error)
        reason = gettext_noop("Didox hisobi bloklangan (kod %(status)s). Didox bilan bog'laning.") if status == 423 else (
            gettext_noop("Didox kirishga ruxsat bermadi (kod %(status)s). Token, INN yoki parol noto'g'ri."))
        reason %= {'status': status}
        _forget_password(account, reason)
        raise DidoxError(reason)
    if account.company:
        token, status = _ask_token(account, f'/v1/auth/company/{account.company}/login/ru', {}, token)
        if not token:
            reason = gettext_noop(
                "Bu JSHSHIR egasi Didoxda tashkilot nomidan ishlay olmaydi (kod %(status)s).") % {'status': status}
            _save(account, enabled=False, retry_at=None, last_error=reason)
            raise DidoxError(reason)
    _save(account, user_token=token, user_token_until=now + TOKEN_LIFE, retry_at=None, last_error='')


def _ask_token(account, path, data, user_token=None):
    """(token, status). No token: Didox refused. Raises DidoxError when it could not answer."""
    try:
        response = requests.post(
            f'{settings.DIDOX_URL}{path}', json=data, headers=_headers(account, user_token), timeout=TIMEOUT)
    except requests.RequestException as error:
        logger.warning("Didox login: %s", type(error).__name__)
        raise NoAnswer(NO_ANSWER) from None
    status = response.status_code
    answer = read(response) if status == 200 else None
    token = answer.get('token') if isinstance(answer, dict) else None
    if not token:
        logger.error("Didox refused the login (HTTP %s)", status)
        if status >= 500:
            raise DidoxError(OUT_OF_ORDER % {'status': status})
    return token, status


def _forget_password(account, reason):
    """
    Without the password it cannot be sent again by mistake: the admin has to type it. The same
    login can be saved for another organisation too, where it would count as one more wrong password.
    """
    refused = {'login': account.login, 'password': account.password}
    changes = {'enabled': False, 'password': '', 'retry_at': None, 'last_error': reason}
    _save(account, **changes)
    for model in (DidoxSettings, DidoxAccount):
        for same in model.objects.filter(**refused):
            _save(same, **changes)


def call(account, path, data=None, timeout=TIMEOUT):
    """
    The answer to a GET, or to a POST of `data`. It can still be a refusal (HTTP 4xx), which
    the caller understands better. Signs in first when needed.
    """
    for attempt in range(2):
        if not account.user_token or not account.user_token_until or account.user_token_until < timezone.now():
            login(account)
        options = {'headers': {**_headers(account, account.user_token), 'Accept-Language': 'uz'}, 'timeout': timeout}
        try:
            url = f'{settings.DIDOX_URL}{path}'
            response = requests.get(url, **options) if data is None else requests.post(url, json=data, **options)
        except requests.RequestException as error:
            logger.warning("Didox: %s", type(error).__name__)
            raise NoAnswer(NO_ANSWER) from None
        if response.status_code != 401:
            break
        _save(account, user_token='')  # ended early: log in again once
    status = response.status_code
    if status in (401, 403):
        raise DidoxError(gettext_noop("Didox bu amalga ruxsat bermadi (kod %(status)s).") % {'status': status})
    if status >= 500:
        raise DidoxError(OUT_OF_ORDER % {'status': status})
    return response


def _headers(account, user_token=None):
    headers = {'Partner-Authorization': account.partner_token, 'Accept': 'application/json'}
    return {**headers, 'user-key': user_token} if user_token else headers


def _save(account, **changes):
    """Only these columns, so that settings the admin saves at the same moment are kept."""
    for name, value in changes.items():
        setattr(account, name, value)
    account.save(update_fields=list(changes))


def read(response):
    """The JSON of an answer."""
    try:
        return response.json()
    except ValueError:
        raise DidoxError(gettext_noop("Didox javobini o'qib bo'lmadi (kod %(status)s).") % {
            'status': response.status_code}) from None


def _text(value):
    return ' '.join(str(value).split()) if isinstance(value, (str, int)) else ''
