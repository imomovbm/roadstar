"""
Additional agreements (qo'shimcha kelishuv): what they change, and what is in force after them.

An agreement never touches its contract. It keeps the whole new product table in AgreementItem and the new
points in AgreementContext. Every agreement starts from what the earlier ones left, so only the last one can
still be changed or deleted. ContractNew.goods_agreement names the one whose table is in force: lists and
totals count its sum (ContractNew.CURRENT_SUMM), while the contract and its files keep their own.
"""
import re
from collections import defaultdict

from django.db import transaction
from django.db.models import F, Sum
from django.utils.translation import gettext as _

from products.models import Mahsulot
from . import activity
from .clauses import clean_clause, plain_text
from .columns import extra_inputs
from .goods import contract_columns
from .models import Agreement, AgreementContext, AgreementItem, ContractItem, ContractNew
from .sections import contract_sections
from .services import parse_items

PLACEHOLDER = 1  # this product is never shown in a document, see goods.contract_lines()


class AgreementError(ValueError):
    """The agreement cannot be saved. The message is for the user."""


def may_change(contract):
    """Contracts that can get an additional agreement: the signed ones too, only not the cancelled."""
    return contract.status != ContractNew.CANCELED and not contract.deleted


def last_agreement(contract):
    return contract.agreement.filter(deleted=False).order_by('-pk').first()


# --------------------------------------------------------------------------
# What is in force
# --------------------------------------------------------------------------

def _goods_agreement(contract, before=None):
    rows = contract.agreement.filter(deleted=False, summ__isnull=False)
    if before is not None:
        rows = rows.filter(pk__lt=before.pk)
    return rows.order_by('-pk').first()


def _products(rows):
    return list(rows.filter(deleted=False).exclude(item=PLACEHOLDER).select_related('item').order_by('pk'))


def goods_before(contract, agreement=None):
    """The product rows in force now, or before the given agreement."""
    earlier = _goods_agreement(contract, agreement)
    return _products(earlier.items if earlier else contract.contract_items)


def agreement_goods(agreement):
    return _products(agreement.items)


def total(rows):
    return sum((row.cost or 0) * (row.amount or 0) for row in rows)


def points_before(contract, agreement=None):
    """{'2.1': text} of the points that agreements have changed until now, or before the given one."""
    rows = AgreementContext.objects.filter(deleted=False, agreement_num__contract=contract, agreement_num__deleted=False)
    if agreement is not None:
        rows = rows.filter(agreement_num__lt=agreement.pk)
    return dict(rows.order_by('agreement_num', 'pk').values_list('paragraph_number', 'paragraph_text'))


def agreement_points(agreement):
    """[(number, text)] in the order of the contract."""
    return list(agreement.agreement_contexts.filter(deleted=False).order_by('pk').values_list('paragraph_number', 'paragraph_text'))


# --------------------------------------------------------------------------
# The form
# --------------------------------------------------------------------------

def points_for_form(contract, agreement=None, chosen=None):
    """
    The sections of the contract with the texts in force. `chosen` is {'2.1': text}: the points that the
    agreement changes, with their new text.
    """
    changed, chosen = points_before(contract, agreement), dict(chosen or {})
    sections = [{'number': section['number'], 'header': section['header'], 'points': [{
        'key': clause['number'].replace('.', '_'), 'number': clause['number'], 'on': clause['number'] in chosen,
        'text': chosen.pop(clause['number'], changed.get(clause['number'], clause['text'])),
    } for clause in section['clauses']]} for section in contract_sections(contract)]
    if chosen:  # points that the contract itself no longer has
        sections.append({'number': '', 'header': '', 'points': [
            {'key': number.replace('.', '_'), 'number': number, 'on': True, 'text': text} for number, text in chosen.items()]})
    return sections


def read_points(post):
    """{'2.1': text} from the fields text_2_1, without the empty ones."""
    points = {}
    for key, value in post.items():
        match = re.fullmatch(r'text_(\d+)_(\d+)', key)
        text = clean_clause(value) if match else ''
        if text:
            points[f'{match[1]}.{match[2]}'] = text
    return points


def read_goods(contract, post):
    return [row for row in parse_items(post, contract_columns(contract))[0] if row['item_id'] != PLACEHOLDER]


def _says(row, columns):
    """What a product row says in a table with these columns: rows that say the same are the same."""
    return {'item': row.item_id, 'cost': row.cost or 0, 'amount': row.amount or 0, 'note': row.note or '',
            'extras': extra_inputs(columns, row.extra)}


def _differ(new, old, columns):
    return [_says(row, columns) for row in new] != [_says(row, columns) for row in old]


def save_agreement(contract, post, agreement=None):
    """Make an agreement, or change the last one. Raises AgreementError when it would change nothing."""
    goods, points = [AgreementItem(**row) for row in read_goods(contract, post)], read_points(post)
    with transaction.atomic():
        # two people at the same moment get different numbers
        contract = ContractNew.objects.select_for_update(of=('self',)).get(pk=contract.pk)
        if agreement is not None and agreement != last_agreement(contract):
            raise AgreementError(_("Faqat oxirgi kelishuvni o'zgartirish mumkin."))
        wanted = {row.item_id for row in goods}
        if Mahsulot.objects.filter(pk__in=wanted).count() != len(wanted):
            raise AgreementError(_("Tanlangan mahsulot topilmadi. Sahifani yangilab, qayta urinib ko'ring."))
        before = goods_before(contract, agreement)
        changes_goods = bool(goods) and _differ(goods, before, contract_columns(contract))
        if not changes_goods and not points:
            raise AgreementError(_("Hech narsa o'zgarmadi. Mahsulotlar jadvalini o'zgartiring yoki kamida bitta bandni tanlang."))

        if agreement is None:
            latest = Agreement.objects.filter(contract=contract).order_by('-pk').first()  # a deleted one keeps its number
            agreement = Agreement(contract=contract, code=(latest.code or 0) + 1 if latest else 1)
            old_points = {}
        else:
            before = agreement_goods(agreement) or before  # the log compares with what was here a moment ago
            old_points = dict(agreement_points(agreement))
        agreement.summ = total(goods) if changes_goods else None
        agreement.save()
        agreement.items.all().delete()
        agreement.agreement_contexts.all().delete()
        if changes_goods:
            for row in goods:
                row.agreement = agreement
            AgreementItem.objects.bulk_create(goods)
        AgreementContext.objects.bulk_create([
            AgreementContext(agreement_num=agreement, paragraph_number=number, paragraph_text=text)
            for number, text in sorted(points.items(), key=lambda point: [int(part) for part in point[0].split('.')])
        ])
        _put_in_force(contract)

        after = agreement_goods(agreement) or goods_before(contract, agreement)
        activity.record(agreement, changes=activity.goods_changes(activity.goods(before), activity.goods(after)) + [
            [f'point {number}', plain_text(old_points[number]) if number in old_points else None,
             plain_text(points[number]) if number in points else None]
            for number in dict.fromkeys([*old_points, *points]) if old_points.get(number) != points.get(number)])
    return agreement


def delete_agreement(contract, agreement):
    with transaction.atomic():
        contract = ContractNew.objects.select_for_update(of=('self',)).get(pk=contract.pk)
        if agreement != last_agreement(contract):
            raise AgreementError(_("Faqat oxirgi kelishuvni o'chirish mumkin."))
        agreement.deleted = True
        agreement.save(update_fields=['deleted'])
        _put_in_force(contract)


def _put_in_force(contract):
    # .update(): updated_at is shown as the day on which the contract was closed
    ContractNew.objects.filter(pk=contract.pk).update(goods_agreement=_goods_agreement(contract))


# --------------------------------------------------------------------------
# What changed, for the staff
# --------------------------------------------------------------------------

def compare_goods(before, after, columns):
    """
    [{'name', 'old', 'new', 'texts'}] for every product that differs. `old` and `new` are product rows, None for a
    product that was added or removed. `texts` are the note and the contract's own columns that differ, each as
    (title, old, new). Rows of the same product are paired in their order.
    """
    old = defaultdict(list)
    for row in before:
        old[row.item_id].append(row)
    changes = []
    for row in after:
        was = old[row.item_id].pop(0) if old[row.item_id] else None
        if was is None or _differ([was], [row], columns):
            changes.append({'name': row.item.item_name, 'old': was, 'new': row, 'texts': was and _texts(was, row, columns)})
    return changes + [{'name': row.item.item_name, 'old': row, 'new': None} for rows in old.values() for row in rows]


def _texts(old, new, columns):
    pairs = [(_("Izoh"), old.note, new.note)] + [
        (was['title'], was['value'], now['value'])
        for was, now in zip(extra_inputs(columns, old.extra), extra_inputs(columns, new.extra))]
    return [pair for pair in pairs if pair[1] != pair[2]]


# --------------------------------------------------------------------------
# What was sold, for the home page
# --------------------------------------------------------------------------

def goods_sold(contracts):
    """[{'name', 'items', 'pieces', 'summ'}]: the products of these contracts, as their agreements left them."""
    sources = [
        ContractItem.objects.filter(contract__in=contracts.filter(goods_agreement=None)),
        AgreementItem.objects.filter(agreement__in=contracts.values('goods_agreement')),
    ]
    sold = {}
    for rows in sources:
        for row in (rows.filter(deleted=False).values('item', name=F('item__item_name'))
                    .annotate(pieces=Sum('amount'), summ=Sum(F('cost') * F('amount')))):
            product = sold.setdefault(row['name'], {'name': row['name'], 'items': set(), 'pieces': 0, 'summ': 0})
            product['items'].add(row['item'])
            product['pieces'] += row['pieces'] or 0
            product['summ'] += row['summ'] or 0
    return list(sold.values())
