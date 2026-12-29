"""
Which columns the product table of a contract has. Edited in the points editor beside the text, first in the
template of the organisation (ContractTemplate.columns), then, copied from there, in the contract itself
(ContractNew.columns):

    [{"data": "name", "title": "Маҳсулот номи"}, {"data": "total", "title": "Жами"}, ...]

`data` is a key of COLUMNS in goods.py. None instead of a list is the table that every contract had before:
contracts from that time keep it.
"""
import json

from django.utils.translation import gettext as _, gettext_lazy

from .goods import COLUMNS, Line, goods_table, standard_columns
from .sections import SectionsError

MAX_TITLE = 100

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
}

# The product that the editor and the preview of a template show.
SAMPLE = Line(name='Автошина 315/80 R22.5', code='04011001001000000', cypher_code='4780000000017', measurement='1',
              amount=2, cost=3_360_000)


def read_columns(raw):
    """The columns that the editor sent, checked, or None for the standard table. Raises SectionsError."""
    try:
        rows = json.loads(raw)
    except ValueError:
        rows = None
    columns = read_rows(rows, COLUMNS)
    if not any(column['data'] == 'name' for column in columns):
        raise SectionsError(_("Jadvalda mahsulot nomi bo'lishi kerak."))
    return None if columns == standard_columns() else columns


def read_rows(rows, kinds):
    """The columns of the table, or the lines of the last section (parties.py): [{data, title}], each of `kinds` once."""
    try:
        rows = [{'data': str(row['data']), 'title': ' '.join(str(row['title'] or '').split())} for row in rows]
    except (KeyError, TypeError):
        rows = []
    shown = {row['data'] for row in rows}
    if not rows or len(shown) < len(rows) or not shown <= set(kinds):
        raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))
    if any(not row['title'] or len(row['title']) > MAX_TITLE for row in rows):
        raise SectionsError(_("Har bir ustun va qatorga nom yozing, ko'pi bilan %(count)s ta belgi.") % {'count': MAX_TITLE})
    return rows


def columns_for_editor(columns, standard):
    """What static/roadstar/js/rows.js works with. `standard` are the columns that it can put back."""
    [sample] = goods_table([SAMPLE], [{'data': data} for data in NAMES]).rows
    return {
        'now': columns or standard_columns(),
        'standard': standard or standard_columns(),
        'data': [{'key': data, 'name': str(name), 'title': COLUMNS[data].title, 'align': COLUMNS[data].align, 'sample': cell.text}
                 for (data, name), cell in zip(NAMES.items(), sample)],
    }
