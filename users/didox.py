"""
Client details from the Didox partner API: https://api-docs.didox.uz/ru/integrators-utils

Didox adds what soliq.uz lacks: the bank account, the MFO and the bank's name.
It is optional: the top admin turns it on at /users/didox, and until then nothing here is called.

Didox blocks an account for good after 25 wrong passwords. So a refused password is sent
once: Didox is turned off, and only the admin can turn it on again.
"""
import logging
from datetime import timedelta

import requests
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_noop

from .models import DidoxSettings

logger = logging.getLogger(__name__)

URL = 'https://api-partners.didox.uz'
TIMEOUT = (3, 5)
TOKEN_LIFE = timedelta(minutes=350)   # Didox ends a login after 360 minutes
BANKS_LIFE = timedelta(days=7)


class DidoxError(Exception):
    """
    Didox could not be asked. The text is for the admin and the log, not for the operator.
    It is Uzbek, because it is also saved: translate_stored() shows it in the admin's language.
    """


def account():
    """The settings when Didox is turned on, otherwise None."""
    return DidoxSettings.objects.filter(pk=DidoxSettings.PK, enabled=True).first()


def fetch(account, number):
    """The untranslated Didox answer about an INN or JSHSHIR, or None if there is none."""
    response = _get(account, f'/v1/utils/info/{number}')
    if 400 <= response.status_code < 500:
        return None
    data = _json(response)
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
            rows = _json(_get(account, '/v1/banks/all'))
            banks = {_text(row.get('bankId')): _text(row.get('name')) for row in rows}
        except (DidoxError, AttributeError, TypeError) as error:
            logger.warning("Didox bank list: %s", error)
        else:
            _save(account, banks=banks, banks_at=timezone.now())
    return account.banks.get(mfo, '')


def login(account):
    """Get a new user token. A refusal turns Didox off."""
    now = timezone.now()
    # One attempt at a time, whatever the number of processes. This is written before
    # the password is sent, so an attempt can never be repeated unnoticed.
    may_try = DidoxSettings.objects.filter(pk=account.pk, enabled=True).filter(Q(retry_at=None) | Q(retry_at__lte=now))
    if not may_try.update(retry_at=now + timedelta(minutes=1)):
        raise DidoxError(gettext_noop("Didox hozircha kutishni so'ragan. Birozdan keyin qayta urinib ko'ring."))
    try:
        response = requests.post(
            f'{URL}/v1/auth/{account.login}/password/ru',
            json={'password': account.password}, headers=_headers(account), timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        logger.warning("Didox login: %s", type(error).__name__)
        raise DidoxError(gettext_noop("Didox javob bermadi. Keyinroq qayta urinib ko'ring.")) from None

    data = _json(response) if response.status_code == 200 else None
    token = data.get('token') if isinstance(data, dict) else None
    if token:
        _save(account, user_token=token, user_token_until=now + TOKEN_LIFE, retry_at=None, last_error='')
        return
    status = response.status_code
    logger.error("Didox refused the login (HTTP %s)", status)
    if status >= 500:
        raise DidoxError(gettext_noop(
            "Didox xizmatida nosozlik (kod %(status)s). Keyinroq qayta urinib ko'ring.") % {'status': status})
    if status == 429:
        _save(account, retry_at=now + timedelta(hours=1), last_error=gettext_noop(
            "Didox juda ko'p urinish deb javob berdi (kod %(status)s).") % {'status': status})
        raise DidoxError(account.last_error)
    reason = gettext_noop("Didox hisobi bloklangan (kod %(status)s). Didox bilan bog'laning.") if status == 423 else (
        gettext_noop("Didox kirishga ruxsat bermadi (kod %(status)s). Token, INN yoki parol noto'g'ri."))
    reason %= {'status': status}
    # Without the password it cannot be sent again by mistake: the admin has to type it.
    _save(account, enabled=False, password='', retry_at=None, last_error=reason)
    raise DidoxError(reason)


def _get(account, path):
    for attempt in range(2):
        if not account.user_token or not account.user_token_until or account.user_token_until < timezone.now():
            login(account)
        try:
            response = requests.get(
                f'{URL}{path}', timeout=TIMEOUT,
                headers={**_headers(account), 'user-key': account.user_token, 'Accept-Language': 'uz'},
            )
        except requests.RequestException as error:
            raise DidoxError(f"no answer: {type(error).__name__}") from None
        if response.status_code != 401:
            break
        _save(account, user_token='')  # ended early: log in again once
    if response.status_code in (401, 403) or response.status_code >= 500:
        raise DidoxError(f"HTTP {response.status_code}")
    return response


def _headers(account):
    return {'Partner-Authorization': account.partner_token, 'Accept': 'application/json'}


def _save(account, **changes):
    """Only these columns, so that settings the admin saves at the same moment are kept."""
    for name, value in changes.items():
        setattr(account, name, value)
    account.save(update_fields=list(changes))


def _json(response):
    try:
        return response.json()
    except ValueError:
        raise DidoxError(f"unreadable answer (HTTP {response.status_code})") from None


def _text(value):
    return ' '.join(str(value).split()) if isinstance(value, (str, int)) else ''
