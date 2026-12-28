"""
Which columns the product table of a contract has. Edited in the points editor beside the text, first in the
template of the organisation (ContractTemplate.columns), then, copied from there, in the contract itself
(ContractNew.columns):

    [{"data": "name", "title": "Маҳсулот номи"}, {"data": "text", "id": "3f2a9c01d7e4", "title": "Ранги"}, ...]

`data` is a key of COLUMNS in goods.py. The values of a "text" column are typed on the contract form for each
product, and kept in ContractItem.extra under the `id` of the column. None instead of a list is the table that
every contract had before: contracts from that time keep it.
"""
import json
import re
from uuid import uuid4

from django.utils.translation import gettext as _, gettext_lazy

from .goods import COLUMNS, TEXT, Line, goods_table, standard_columns
from .sections import SectionsError

MAX_COLUMNS, MAX_TITLE, MAX_VALUE = 14, 100, 300
ID = re.compile(r'[0-9a-f]{12}')

# What a column can show, as the editor calls it. The titles in the document itself are in goods.py.
NAMES = {
    'number': gettext_lazy("Tartib raqami"),
    'name': gettext_lazy("Mahsulot nomi va izohi"),
    'code': gettext_lazy("MXIK kodi"),
    'cypher_code': gettext_lazy("Shtrix kod"),
    'unit': gettext_lazy("O'lchov birligi"),
    'amount': gettext_lazy("Miqdori"),
    'cost_net': gettext_lazy("Bittasining narxi, QQSsiz"),
    'cost': gettext_lazy("Bittasining narxi, QQS bilan"),
    'net': gettext_lazy("Jami summa, QQSsiz"),
    'vat_rate': gettext_lazy("QQS stavkasi"),
    'vat': gettext_lazy("QQS summasi"),
    'total': gettext_lazy("Jami summa, QQS bilan"),
    TEXT: gettext_lazy("Qo'lda yoziladi"),
}

# The product that the editor and the preview of a template show.
SAMPLE = Line(name='Автошина 315/80 R22.5', code='04011001001000000', cypher_code='4780000000017', measurement='1',
              amount=2, cost=3_360_000)


def read_columns(raw):
    """The columns that the editor sent, checked, or None for the standard table. Raises SectionsError."""
    try:
        posted = [{'data': str(column['data']), 'title': ' '.join(str(column['title']).split()), 'id': str(column.get('id'))}
                  for column in json.loads(raw)]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))
    if len(posted) > MAX_COLUMNS:
        raise SectionsError(_("Jadvalda ko'pi bilan %(count)s ta ustun bo'lishi mumkin.") % {'count': MAX_COLUMNS})
    columns, used = [], set()
    for column in posted:
        data, title, key = column['data'], column['title'], column['id']
        if not title or len(title) > MAX_TITLE:
            raise SectionsError(_("Jadval ustuniga nom yozing, ko'pi bilan %(count)s ta belgi.") % {'count': MAX_TITLE})
        if data == TEXT:
            if not ID.fullmatch(key) or key in used:
                key = uuid4().hex[:12]
            columns.append({'data': data, 'id': key, 'title': title})
        elif data in COLUMNS and data not in used:
            key = data
            columns.append({'data': data, 'title': title})
        else:
            raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))
        used.add(key)
    if 'name' not in used:
        raise SectionsError(_("Jadvalda mahsulot nomi bo'lishi kerak."))
    return None if columns == standard_columns() else columns


def extra_inputs(columns, extra=None):
    """The inputs of one product on the contract form: one for each "text" column. `extra` is ContractItem.extra."""
    return [{'name': _input(column), 'title': column['title'], 'value': (extra or {}).get(column['id'], '')}
            for column in _text_columns(columns)]


def read_extras(post, columns):
    """ContractItem.extra of every product row that the contract form sent."""
    extras = [{} for _row in post.getlist('product[]')]
    for column in _text_columns(columns):
        for extra, value in zip(extras, post.getlist(_input(column))):
            value = ' '.join(value.split())[:MAX_VALUE]
            if value:
                extra[column['id']] = value
    return extras


def _text_columns(columns):
    return [column for column in columns or [] if column['data'] == TEXT]


def _input(column):
    return f"extra-{column['id']}[]"


def columns_for_editor(columns, standard):
    """What static/roadstar/js/columns.js works with. `standard` are the columns that it can put back."""
    [sample] = goods_table([SAMPLE], [{'data': data} for data in NAMES]).rows
    return {
        'columns': columns or standard_columns(),
        'standard': standard or standard_columns(),
        'data': [{'key': data, 'name': str(name), 'title': COLUMNS[data].title, 'align': COLUMNS[data].align, 'sample': cell.text}
                 for (data, name), cell in zip(NAMES.items(), sample)],
        'most': MAX_COLUMNS,
    }
