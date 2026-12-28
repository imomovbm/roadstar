"""
The table of products in a contract, the same on the page, in the PDF and in the Word file.

    table = goods_table(contract_lines(contract), contract_columns(contract))

A line is one product with its price and quantity, a column says what is shown of it. The writers in
paper.py and contracts/_goods.html only draw the table that they get.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

VAT_PERCENT = 12
NO_BREAK = '\u00a0'  # between thousands: a number is never cut at the end of a line
MEASUREMENTS = {'1': 'Dona', '2': 'Litr'}


def number(value, decimals=2):
    """1234567.5 -> '1 234 567.50'"""
    return f'{value:,.{decimals}f}'.replace(',', NO_BREAK)


@dataclass
class Line:
    name: str = ''
    note: str = ''         # "Izoh": printed right after the name
    code: str = ''
    cypher_code: str = ''
    measurement: str = ''  # a key of MEASUREMENTS
    amount: int = 0
    cost: int = 0          # the price of one, with VAT
    extra: dict = field(default_factory=dict)  # texts of the free columns: {column id: text}

    @classmethod
    def of(cls, row):
        """A line from a ContractItem, or from anything else with item, cost, amount and note."""
        item = row.item
        return cls(
            name=item.item_name or '', note=row.note or '', code=item.code or '', cypher_code=item.cypher_code or '',
            measurement=item.measurement or '', amount=row.amount or 0, cost=row.cost or 0,
            extra=getattr(row, 'extra', None) or {},
        )

    @property
    def total(self):
        return Decimal(self.cost) * self.amount

    @property
    def net(self):
        return (self.total * 100 / (100 + VAT_PERCENT)).quantize(Decimal('0.01'), ROUND_HALF_UP)

    @property
    def cost_net(self):
        return (Decimal(self.cost) * 100 / (100 + VAT_PERCENT)).quantize(Decimal('0.01'), ROUND_HALF_UP)

    @property
    def vat(self):
        return self.total - self.net


class Kind(NamedTuple):
    """What a column can show."""
    title: str             # when the column has no title of its own
    text: object           # line -> str
    align: str = 'center'  # 'left', 'center' or 'right'
    total: str = ''        # the property of a line that the last row adds up


COLUMNS = {
    'number': Kind('№', None),
    'name': Kind('Маҳсулот номи (хизматлар)', lambda line: ' '.join(f'{line.name} {line.note}'.split()), 'left'),
    'code': Kind('Товар (хизмат)лар Ягона электрон миллий каталоги бўйича идентификация коди ва номи', lambda line: line.code),
    'cypher_code': Kind('Товар/ хизмат штрих коди', lambda line: line.cypher_code),
    'unit': Kind('Ўлчов бирлиги', lambda line: MEASUREMENTS.get(line.measurement, line.measurement)),
    'amount': Kind('Миқдори', lambda line: number(line.amount, 0)),
    'cost_net': Kind('Нарх (ҚҚС сиз)', lambda line: number(line.cost_net), 'right'),
    'cost': Kind('Нарх (ҚҚС билан)', lambda line: number(line.cost), 'right'),
    'net': Kind('Етказиб бериш қиймати (ҚҚС сиз)', lambda line: number(line.net), 'right', 'net'),
    'vat_rate': Kind('ҚҚС ставка', lambda line: f'{VAT_PERCENT}%'),
    'vat': Kind('ҚҚС сумма', lambda line: number(line.vat), 'right', 'vat'),
    'total': Kind('Етказиш баҳоси ҚҚС билан', lambda line: number(line.total), 'right', 'total'),
    'text': Kind('', None),  # a free text, typed for each line and kept in Line.extra
}
TEXT = 'text'
STANDARD = ('number', 'name', 'code', 'cypher_code', 'unit', 'amount', 'cost', 'net', 'vat_rate', 'vat', 'total')


def standard_columns():
    """The columns that contracts have always had."""
    return [{'data': data, 'title': COLUMNS[data].title} for data in STANDARD]


class Column(NamedTuple):
    data: str   # a key of COLUMNS
    title: str
    align: str


class Cell(NamedTuple):
    text: str
    column: Column


class Table(NamedTuple):
    columns: list  # of Column
    rows: list     # of lists of Cell
    totals: list   # of Cell, empty when no column has anything to add up
    total: Decimal


def goods_table(lines, columns=None):
    """
    `columns` is a list like [{"data": "name", "title": "..."}, {"data": "text", "id": "a1", "title": "..."}].
    None means standard_columns().
    """
    lines = list(lines)
    wanted = [column for column in columns or standard_columns() if column.get('data') in COLUMNS]
    shown = []
    for column in wanted:
        kind = COLUMNS[column['data']]
        shown.append(Column(column['data'], column.get('title') or kind.title, kind.align))

    def text(column, position, line):
        if column['data'] == 'number':
            return str(position)
        if column['data'] == TEXT:
            return str(line.extra.get(column.get('id')) or '')
        return COLUMNS[column['data']].text(line)

    rows = [[Cell(text(column, position, line), head) for column, head in zip(wanted, shown)]
            for position, line in enumerate(lines, 1)]

    totals = []
    if any(COLUMNS[column.data].total for column in shown):
        # "Total" stands under the names, or under the first column that is not added up.
        free = [column for column in shown if not COLUMNS[column.data].total]
        label = next((column for column in free if column.data == 'name'), free[0] if free else None)
        for column in shown:
            added = COLUMNS[column.data].total
            value = number(sum((getattr(line, added) for line in lines), Decimal(0))) if added else ''
            totals.append(Cell('ЖАМИ:' if column is label else value, column))
    return Table(shown, rows, totals, sum((line.total for line in lines), Decimal(0)))


def contract_lines(contract):
    """The products of a contract in the order they were typed. Product 1 is a placeholder and is never shown."""
    rows = contract.contract_items.filter(deleted=False).exclude(item=1).select_related('item').order_by('pk')
    return [Line.of(row) for row in rows]


def contract_columns(contract):
    """The columns of this contract's table. None: the standard ones."""
    return contract.columns
