"""Pages and files of the additional agreements. What an agreement changes is in agreements.py."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DataError, IntegrityError
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from products.models import Mahsulot
from users.models import UserProfile
from .agreements import (
    PLACEHOLDER, AgreementError, agreement_goods, agreement_points, compare_goods, delete_agreement, goods_before,
    last_agreement, may_change, points_for_form, read_goods, read_points, save_agreement, total,
)
from .goods import contract_columns
from .models import Agreement, AgreementItem, ContractNew
from .paper import parties
from .utils import agreement_qr_url, agreement_text, generate_agreement_docx, generate_agreement_pdf, qr_base64
from .views import SAVE_ERROR, _contract, blank_row, item_rows, product_options


def _agreement(contract, num):
    return get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)


def _cannot_change(request, contract):
    messages.warning(request, _("%(code)s-shartnoma bekor qilingan, unga qo'shimcha kelishuv tuzib bo'lmaydi.") % {'code': contract.code})
    return redirect('contracts:detail', pk=contract.pk)


@login_required
def edit_agreement(request, pk, num=None):
    """The form: the product table on top, the points below. A new agreement, or the last one again."""
    contract = _contract(request, pk, deleted=False)
    agreement = _agreement(contract, num) if num else None
    if not may_change(contract):
        return _cannot_change(request, contract)
    if agreement and agreement != last_agreement(contract):
        messages.warning(request, _("Faqat oxirgi kelishuvni o'zgartirish mumkin."))
        return redirect('contracts:additional', pk=contract.pk, num=agreement.pk)

    columns, before = contract_columns(contract), goods_before(contract, agreement)
    if request.method == 'POST':
        try:
            saved = save_agreement(contract, request.POST, agreement)
            messages.success(request, _("Qo'shimcha kelishuv saqlandi."))
            return redirect('contracts:additional', pk=contract.pk, num=saved.pk)
        except AgreementError as error:
            messages.warning(request, str(error))
        except (IntegrityError, DataError):
            messages.warning(request, SAVE_ERROR)
        points = read_points(request.POST)
        typed = [AgreementItem(**row) for row in read_goods(contract, request.POST)]
        known = Mahsulot.objects.in_bulk([row.item_id for row in typed])
        rows = item_rows([row for row in typed if row.item_id in known] or before, columns)
    else:
        rows = item_rows(agreement and agreement_goods(agreement) or before, columns)
        points = dict(agreement_points(agreement)) if agreement else {}

    products = Mahsulot.objects.filter(Q(deleted=False) | Q(pk__in=[row['id'] for row in rows]))
    return render(request, "contracts/agreement_form.html", {
        "profile": UserProfile.objects.select_related('department').get(user=request.user),
        "contract": contract,
        "agreement": agreement,
        "rows": rows,
        "blank_row": blank_row(columns),
        "before": [{**row, 'extras': {extra['name']: extra['value'] for extra in row['extras']}} for row in item_rows(before, columns)],
        "summ_before": total(before),
        "products": product_options(products.exclude(pk=PLACEHOLDER)),
        "sections": points_for_form(contract, agreement, points),
    })


@login_required
def show_agreement(request, pk, num):
    contract = _contract(request, pk, deleted=False)
    agreement = _agreement(contract, num)
    changes = []
    if agreement.changes_goods:
        changes = compare_goods(goods_before(contract, agreement), agreement_goods(agreement), contract_columns(contract))
    return render(request, "contracts/additional_agreement.html", {
        "profile": UserProfile.objects.select_related('department').get(user=request.user),
        "contract": contract,
        "additional": agreement,
        "text": agreement_text(contract, agreement),
        "changes": changes,
        "summ_before": total(goods_before(contract, agreement)),
        "may_edit": may_change(contract) and agreement == last_agreement(contract),
        "sides": parties(contract),
        "qr": qr_base64(agreement_qr_url(contract, agreement)),
    })


@require_POST
@login_required
def remove_agreement(request, pk, num):
    contract = _contract(request, pk, deleted=False)
    agreement = _agreement(contract, num)
    if not may_change(contract):
        return _cannot_change(request, contract)
    try:
        delete_agreement(contract, agreement)
    except AgreementError as error:
        messages.warning(request, str(error))
        return redirect('contracts:additional', pk=contract.pk, num=agreement.pk)
    messages.success(request, _("%(code)s-kelishuv o'chirildi.") % {'code': agreement.code})
    return redirect('contracts:detail', pk=contract.pk)


@login_required
def make_public_agreement(request, pk, num):
    contract = _contract(request, pk)
    if not contract.is_public:
        contract.make_public()

    additional = _agreement(contract, num)
    additional.is_public = True
    additional.save()

    messages.success(request, _("%(code)s-kelishuv uchun QR kod yaratildi. PDF va Word tayyor.") % {'code': additional.code})
    return redirect('contracts:additional', pk=contract.pk, num=additional.pk)


def _public(token, num):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return contract, _agreement(contract, num)


@login_required
def agreement_pdf_view(request, token, num):
    contract, agreement = _public(token, num)
    return generate_agreement_pdf(contract.pk, agreement.pk)


@login_required
def agreement_docx_view(request, token, num):
    contract, agreement = _public(token, num)
    return generate_agreement_docx(contract.pk, agreement.pk)


@csrf_exempt
def public_agreement_pdf_view(request, token, num):
    contract, agreement = _public(token, num)
    if not agreement.is_public:
        return HttpResponse(_("Ushbu shartnoma ommaviy ko‘rinishda emas."), status=403)
    return generate_agreement_pdf(contract.pk, agreement.pk)
