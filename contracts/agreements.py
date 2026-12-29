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
from django.db.models import Count, F, Q, Sum
from django.utils.translation import gettext as _

from products.models import Mahsulot
from . import activity
from .clauses import clean_clause, plain_text
from .models import Agreement, AgreementContext, AgreementItem, ContractItem, ContractNew
from .sections import contract_sections
from .services import BAD_ITEM, parse_items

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


def read_goods(post):
    return [AgreementItem(**row) for row in parse_items(post)[0] if row['item_id'] != PLACEHOLDER]


def _differ(new, old):
    """Whether two lists of product rows say anything else than each other."""
    def says(rows):
        return [(row.item_id, row.cost or 0, row.amount or 0, row.note or '') for row in rows]
    return says(new) != says(old)


def save_agreement(contract, post, agreement=None):
    """Make an agreement, or change the last one. Raises AgreementError when it would change nothing."""
    goods, points = read_goods(post), read_points(post)
    with transaction.atomic():
        # two people at the same moment get different numbers
        contract = ContractNew.objects.select_for_update(of=('self',)).get(pk=contract.pk)
        if agreement is not None and agreement != last_agreement(contract):
            raise AgreementError(_("Faqat oxirgi kelishuvni o'zgartirish mumkin."))
        if any(row.amount < 1 or row.cost < 0 for row in goods):
            raise AgreementError(BAD_ITEM)
        wanted = {row.item_id for row in goods}
        if Mahsulot.objects.filter(pk__in=wanted).count() != len(wanted):
            raise AgreementError(_("Tanlangan mahsulot topilmadi. Sahifani yangilab, qayta urinib ko'ring."))
        before = goods_before(contract, agreement)
        changes_goods = bool(goods) and _differ(goods, before)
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
        changes = activity.goods_changes(activity.goods(before), activity.goods(after)) + [
            [f'point {number}', plain_text(old_points[number]) if number in old_points else None,
             plain_text(points[number]) if number in points else None]
            for number in dict.fromkeys([*old_points, *points]) if old_points.get(number) != points.get(number)]
        if changes:
            activity.record(agreement, changes=changes)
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

def compare_goods(before, after):
    """
    [{'name', 'old', 'new'}] for every product that differs. `old` and `new` are product rows, None for a
    product that was added or removed. Rows of the same product are paired in their order.
    """
    old = defaultdict(list)
    for row in before:
        old[row.item_id].append(row)
    changes = []
    for row in after:
        was = old[row.item_id].pop(0) if old[row.item_id] else None
        if was is None or _differ([was], [row]):
            changes.append({'name': row.item.item_name, 'old': was, 'new': row})
    return changes + [{'name': row.item.item_name, 'old': row, 'new': None} for rows in old.values() for row in rows]


# --------------------------------------------------------------------------
# What was sold, for the home page
# --------------------------------------------------------------------------

def goods_sold(departments, since):
    """
    What the contracts of these organisations (None: of all) sold, as their agreements left them, in one row for
    each product name: `items` with the ids, `all_pieces`, and for the contracts from the day `since` on: `recent`
    (how many table rows), `pieces` and `summ`.
    """
    sources = [
        ('contract', ContractItem.objects.filter(contract__goods_agreement=None)),
        ('agreement__contract', AgreementItem.objects.filter(agreement=F('agreement__contract__goods_agreement'))),
    ]
    numbers = ('all_pieces', 'recent', 'pieces', 'summ')
    found = []
    for contract, rows in sources:
        rows = rows.filter(**{f'{contract}__deleted': False, f'{contract}__canceled': False}, deleted=False).exclude(item=PLACEHOLDER)
        if departments is not None:
            rows = rows.filter(**{f'{contract}__partner__in': departments})
        recent = Q(**{f'{contract}__created_date__gte': since})
        found += rows.values('item').annotate(
            all_pieces=Sum('amount'), recent=Count('pk', filter=recent), pieces=Sum('amount', filter=recent),
            summ=Sum(F('cost') * F('amount'), filter=recent))

    names = dict(Mahsulot.objects.filter(pk__in={row['item'] for row in found}).values_list('pk', 'item_name'))
    sold = {}
    for row in found:
        name = names[row['item']]
        product = sold.setdefault(name, {'name': name, 'items': set(), **dict.fromkeys(numbers, 0)})
        product['items'].add(row['item'])
        for number in numbers:
            product[number] += row[number] or 0
    return list(sold.values())
