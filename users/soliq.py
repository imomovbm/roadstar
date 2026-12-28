"""Company and YATT lookup at my3.soliq.uz, translated into our own form fields."""
import logging
import re

import requests
from django.conf import settings
from django.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)

API = "https://my3.soliq.uz/api/remote-access-api"
LETTERS = str.maketrans({
    'ş': 'sh', 'Ş': 'Sh', 'ç': 'ch', 'Ç': 'Ch', 'ö': "o'", 'Ö': "O'", 'ğ': "g'", 'Ğ': "G'",
})


class SoliqError(Exception):
    """Carries the text shown to the operator and the HTTP status to answer with."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def fetch_company(tin):
    """The untranslated soliq.uz answer about a company."""
    return _get(f"company/info/{tin}", {'type': 'full'})


def fetch_entrepreneur(pinfl, passport):
    """The untranslated soliq.uz answer about a YATT."""
    return _get(f"entrepreneur/info/{pinfl}", {
        'passportSeries': passport[:2].upper(), 'passportNumber': passport[2:],
    })


def lookup_company(tin):
    data = fetch_company(tin)
    company = _dict(data, 'company')
    billing = _dict(data, 'companyBillingAddress')
    street = _text(billing.get('streetName')) or _text(company.get('streetName'))
    # Some streets already begin with the village, spelled in another way.
    village = '' if re.search(r'\b(mfy|mahalla)', street, re.I) else _text(company.get('villageName'))
    # Seen missing from a live answer (2026-12-28), so expect empty contacts.
    contacts = [_dict(data, 'companyContact'), _dict(data, 'directorContact')]
    return _found(company.get('name'), {
        'tin_number': tin,
        'client_name': _text(company.get('name')),
        'address': _join(
            ', ', _place(billing, 'region'), _place(billing, 'district'), village, street,
            _numbered(billing.get('house') or company.get('house'), 'uy'),
            _numbered(billing.get('flat') or company.get('flat'), 'xonadon'),
        ),
        'phone_number': _phone(*(c.get('phone') for c in contacts)),
        'email': _email(*(c.get('email') for c in contacts)),
        'head_of_company': _full_name(_dict(data, 'director')),
        'warning': _inactive(company),
    })


def lookup_entrepreneur(pinfl, passport):
    data = fetch_entrepreneur(pinfl, passport)
    person = _full_name(_dict(data, 'entrepreneurshipDirector'))
    form_name = _text(_dict(data, 'formName').get('uz'))
    return _found(person, {
        'pinfl_number': pinfl,
        'passport_series': passport.upper(),
        'tin_number': _text(data.get('tin')),
        'client_name': _join(' ', f'"{person}"', form_name),
        'person_name': person,
        'address': _text(_dict(data, 'entrepreneurshipAddress').get('address')),
        'phone_number': _phone(data.get('phoneNumber')),
        'email': _email(data.get('email')),
        'head_of_company': person,
    })


def _get(path, params):
    if not settings.SOLIQ_API_KEY:
        logger.error("SOLIQ_API_KEY is missing from .env")
        raise SoliqError(_("Soliq xizmati sozlanmagan"), 503)
    kind = path.split('/')[0]  # the full path holds a JSHSHIR: keep it out of the log
    try:
        response = requests.get(
            f"{API}/{path}", params=params, timeout=(5, 15),
            headers={"X-API-KEY": settings.SOLIQ_API_KEY, "Accept": "application/json"},
        )
    except requests.RequestException as error:
        logger.error("soliq.uz %s lookup failed: %s", kind, type(error).__name__)
        raise SoliqError(_("Soliq xizmati javob bermadi"), 502) from None

    if response.status_code in (401, 403):
        logger.error("soliq.uz refused SOLIQ_API_KEY (HTTP %s)", response.status_code)
        raise SoliqError(_("Soliq xizmati kalitni qabul qilmadi"), 502)
    if response.status_code in (400, 404, 422):
        raise _not_found()
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code != 200 or not isinstance(data, dict):
        logger.error("soliq.uz %s lookup: unexpected answer (HTTP %s)", kind, response.status_code)
        raise SoliqError(_("Soliq xizmati noto'g'ri javob qaytardi"), 502)
    return data


def _not_found():
    return SoliqError(_("Soliq bazasida topilmadi"), 404)


def _found(name, fields):
    if not _text(name):
        raise _not_found()
    return fields


def _dict(data, key):
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _text(value):
    return ' '.join(str(value).split()) if isinstance(value, (str, int)) else ''


def _join(separator, *parts):
    return separator.join(part for part in parts if part)


def _place(address, key):
    return _latin(_dict(address, key).get('name_uz_latn'))


def _latin(value):
    """soliq.uz writes some texts in the new alphabet ("şahar"). Contracts use the usual one ("shahar")."""
    return _text(value).translate(LETTERS)


def _numbered(value, unit):
    text = _text(value)
    return f'{text}-{unit}' if text.isdigit() else text


def _inactive(company):
    """The status text of a company that soliq.uz does not list as active."""
    status = _dict(company, 'statusDetail')
    if _text(status.get('group')) in ('', 'ACTIVE') and not company.get('liquidationDate'):
        return ''
    return _latin(status.get('name_uz_latn')) or _('faol emas')


def _full_name(person):
    return _join(' ', *(_text(person.get(k)) for k in ('lastName', 'firstName', 'middleName')))


def _phone(*values):
    """The first usable number as +998XXXXXXXXX, the only format the forms accept."""
    values = [_text(value) for value in values]
    for value in values:
        for part in re.split(r'[,;/]', value):
            digits = re.sub(r'\D', '', part)
            if len(digits) == 12 and digits.startswith('998'):
                digits = digits[3:]
            if len(digits) == 9:
                return f'+998{digits}'
    # Nothing readable: show what soliq.uz has, so that the operator can correct it.
    return next((value for value in values if value), '')


def _email(*values):
    return next((email for email in (_text(value).lower() for value in values) if '@' in email), '')
