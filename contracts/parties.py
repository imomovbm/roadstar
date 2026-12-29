"""
The last section of a contract: the addresses and bank details of the two sides, and where they sign.

Its heading and its lines are edited in the points editor beside the text, first in the template of the
organisation (ContractTemplate.parties), then, copied from there, in the contract itself (ContractNew.parties):

    {"heading": "ТОМОНЛАРНИНГ ...", "lines": [{"data": "address", "title": "Адрес"}, {"data": "tin", "title": "ИНН"}, ...]}

`data` is a key of LINES. The values always come from the organisation and the client. None instead of a dict is
the section that every contract had before: contracts from that time keep it.
"""
import json

from django.utils.translation import gettext as _, gettext_lazy

from .columns import read_rows
from .sections import MAX_HEADER, SectionsError

HEADING = "ТОМОНЛАРНИНГ ЮРИДИК МАНЗИЛИ ВА РЕКВИЗИТЛАРИ"

# What a line can show: the title when it has no other, and what the editor calls it.
LINES = {
    'address': ('Адрес', gettext_lazy("Manzil")),
    'tin': ('ИНН', gettext_lazy("INN")),
    'pinfl': ('ЖШШИР', gettext_lazy("JSHSHIR")),
    'passport': ('Паспорт серия', gettext_lazy("Pasport")),
    'account': ('Хисоб рақам', gettext_lazy("Hisob raqami")),
    'bank': ('Банк', gettext_lazy("Bank")),
    'mfo': ('МФО', gettext_lazy("MFO")),
    'phone': ('Тел', gettext_lazy("Telefon")),
    'email': ('Email', "Email"),
    'head': ('Директор', gettext_lazy("Direktor")),
}
STANDARD = ('address', 'tin', 'pinfl', 'passport', 'account', 'bank', 'mfo', 'phone')


def standard_parties():
    """The section that contracts have always had."""
    return {'heading': HEADING, 'lines': [{'data': data, 'title': LINES[data][0]} for data in STANDARD]}


def parties_heading(contract):
    return (contract.parties or standard_parties())['heading']


def parties(contract):
    """
    The two sides at the end of a document: [{title, name, details: [(label, value)], head}].
    A line that a side has nothing to do with is left out, for example the bank of a person.
    """
    lines = (contract.parties or standard_parties())['lines']
    return [{
        'title': side['title'], 'name': side['name'] or '', 'head': side['head'] or '',
        'details': [(line['title'], side['values'][line['data']]) for line in lines if line['data'] in side['values']],
    } for side in _sides(contract)]


def _sides(contract):
    """Both sides with every value they have: {key of LINES: value}."""
    seller, client, person = contract.partner, contract.client_company or contract.client_person, contract.client_person
    head = contract.get_head_of_company()
    return [{
        'title': 'СОТУВЧИ',
        'name': seller and seller.department_name,
        'values': _values(seller, bank=True) if seller else {},
        'head': seller and seller.head_of_company,
    }, {
        'title': 'СОТИБ ОЛУВЧИ',
        'name': contract.get_client_name(),
        'values': _values(client, bank=client is contract.client_company) if client else {},
        'head': head or (person and person.client_name),  # a person signs with their own name
    }]


def _values(side, bank):
    # an organisation has neither of these two fields, a sole trader and a person have them under other names
    pinfl = getattr(side, 'pinfl_number_if_yatt', None) or getattr(side, 'pinfl', None)
    passport = getattr(side, 'passport_series_number_if_yatt', None) or getattr(side, 'passport_number', None)
    values = {'address': side.address, 'phone': side.phone_number}
    if side.tin_number or not pinfl:  # a person or a sole trader may have no INN; then only the JSHSHIR is shown
        values['tin'] = side.tin_number
    if bank:
        values |= {'account': side.account_number, 'bank': side.bank_address, 'mfo': side.mfo}
    optional = {'pinfl': pinfl, 'passport': passport, 'email': side.email, 'head': side.head_of_company}
    values |= {key: value for key, value in optional.items() if value}
    return {key: value or '' for key, value in values.items()}


def read_parties(raw):
    """The heading and the lines that the editor sent, checked, or None for the standard ones. Raises SectionsError."""
    try:
        posted = json.loads(raw)
        heading, rows = ' '.join(str(posted['heading'] or '').split()), posted['lines']
    except (ValueError, KeyError, TypeError):
        raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))
    if not heading or len(heading) > MAX_HEADER:
        raise SectionsError(_("Bo'lim sarlavhasini yozing."))
    result = {'heading': heading, 'lines': read_rows(rows, LINES)}
    return None if result == standard_parties() else result


def parties_for_editor(parties, standard, contract):
    """What static/roadstar/js/rows.js works with. `standard` is what it can put back, `contract` gives the values."""
    return {
        'now': parties or standard_parties(),
        'standard': standard or standard_parties(),
        'data': [{'key': data, 'name': str(name), 'title': title} for data, (title, name) in LINES.items()],
        'sides': [{key: side[key] or '' for key in ('title', 'name', 'values')} for side in _sides(contract)],
    }
