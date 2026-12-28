"""
Client details from the Didox partner API: https://api-docs.didox.uz/ru/integrators-utils

Didox adds what soliq.uz lacks: the bank account, the MFO and the bank's name.
It is optional. Without the three DIDOX_ settings nothing here is called.

Didox blocks an account for good after 25 wrong passwords. So a refused password is
remembered in a cache that all processes share, and is not sent again until .env
changes or somebody runs `manage.py didox_check`.
"""
import hashlib
import logging

import requests
from django.conf import settings
from django.core.cache import caches

logger = logging.getLogger(__name__)

TOKEN_SECONDS = 350 * 60   # Didox tokens live for 360 minutes
BANKS_SECONDS = 7 * 24 * 3600
TIMEOUT = (3, 7)


class DidoxError(Exception):
    """Didox could not be asked. The text is for the log, not for the operator."""


def is_configured():
    return bool(settings.DIDOX_PARTNER_TOKEN and settings.DIDOX_LOGIN and settings.DIDOX_PASSWORD)


def fetch(number):
    """The untranslated Didox answer about an INN or JSHSHIR, or None if there is none."""
    response = _get(f'/v1/utils/info/{number}')
    if 400 <= response.status_code < 500:
        return None
    data = _json(response)
    return data if isinstance(data, dict) and data.get('name') else None


def lookup(number):
    """Our form fields for an INN or JSHSHIR, or None if Didox does not know it."""
    data = fetch(number)
    if data is None:
        return None
    mfo = _text(data.get('mfo'))
    return {
        'tin_number': _text(data.get('tin')),
        'client_name': _text(data.get('name')),
        'address': _text(data.get('address')),
        'account_number': _text(data.get('account')),
        'mfo': mfo,
        'bank_address': bank_name(mfo),
        'head_of_company': _text(data.get('director')),
    }


def bank_name(mfo):
    """The bank's name, or '' when it is unknown. Never fails: it is only a convenience."""
    if not mfo or not is_configured():
        return ''
    cache = caches['shared']
    try:
        banks = cache.get('didox-banks')
        if banks is None:
            rows = _json(_get('/v1/banks/all'))
            banks = {_text(row.get('bankId')): _text(row.get('name')) for row in rows}
            cache.set('didox-banks', banks, BANKS_SECONDS)
    except (DidoxError, OSError, AttributeError, TypeError) as error:
        logger.warning("Didox bank list: %s", error or type(error).__name__)
        return ''
    return banks.get(mfo, '')


def login(retry_refused=False):
    """Return a user token, from the cache when there is one."""
    cache, account = caches['shared'], _account()
    token = cache.get(f'didox-token-{account}')
    if token and not retry_refused:
        return token
    blocked = f'didox-blocked-{account}'
    if cache.get(blocked) and not retry_refused:
        raise DidoxError("the last login was refused, see `manage.py didox_check`")

    try:
        # Set before the attempt: if the cache cannot be written, no password is sent.
        cache.set(blocked, True, 60)
    except OSError as error:
        raise DidoxError(f"cannot write to the cache folder: {error}") from None
    try:
        response = requests.post(
            f'{settings.DIDOX_URL}/v1/auth/{settings.DIDOX_LOGIN}/password/ru',
            json={'password': settings.DIDOX_PASSWORD}, headers=_headers(), timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise DidoxError(f"login failed: {type(error).__name__}") from None
    if response.status_code >= 500:
        raise DidoxError(f"login failed: HTTP {response.status_code}")

    data = _json(response) if response.status_code == 200 else None
    token = data.get('token') if isinstance(data, dict) else None
    if not token:
        # 429 passes by itself. Anything else needs a person.
        cache.set(blocked, True, 3600 if response.status_code == 429 else None)
        logger.error("Didox refused the login (HTTP %s). It is not repeated until .env changes "
                     "or `manage.py didox_check` succeeds.", response.status_code)
        raise DidoxError(f"login refused: HTTP {response.status_code} {response.text[:200]}")
    cache.delete(blocked)
    cache.set(f'didox-token-{account}', token, TOKEN_SECONDS)
    return token


def _get(path):
    for attempt in range(2):
        token = login()
        try:
            response = requests.get(
                f'{settings.DIDOX_URL}{path}', timeout=TIMEOUT,
                headers={**_headers(), 'user-key': token, 'Accept-Language': 'uz'},
            )
        except requests.RequestException as error:
            raise DidoxError(f"no answer: {type(error).__name__}") from None
        if response.status_code != 401:
            break
        caches['shared'].delete(f'didox-token-{_account()}')  # ended early: log in again once
    if response.status_code in (401, 403) or response.status_code >= 500:
        raise DidoxError(f"HTTP {response.status_code}")
    return response


def _headers():
    return {'Partner-Authorization': settings.DIDOX_PARTNER_TOKEN, 'Accept': 'application/json'}


def _account():
    """Changes with every setting that a login depends on. Holds no secret itself."""
    parts = (settings.DIDOX_URL, settings.DIDOX_PARTNER_TOKEN, settings.DIDOX_LOGIN, settings.DIDOX_PASSWORD)
    return hashlib.sha256('\n'.join((*parts, settings.SECRET_KEY)).encode()).hexdigest()[:32]


def _json(response):
    try:
        return response.json()
    except ValueError:
        raise DidoxError(f"unreadable answer (HTTP {response.status_code})") from None


def _text(value):
    return ' '.join(str(value).split()) if isinstance(value, (str, int)) else ''
