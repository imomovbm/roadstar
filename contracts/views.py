import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db import DataError, IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy, pgettext_lazy
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from products.models import Mahsulot
from users.decorators import department_required
from users.listing import paginate, period_presets, requested_period, xlsx_response
from users.models import Client_company, Client_Person, UserProfile
from .clauses import clean_clause
from .models import (
    Agreement, AgreementContext, ContractContext, ContractItem, ContractNew, Notification,
)
from .notifications import notify_contract_status, resend
from .services import create_contract, log_activity, update_contract
from .utils import (
    generate_agreement_pdf, generate_contract_canceled_pdf,
    generate_contract_docx, generate_contract_pdf, get_default_paragraph_text,
    get_qr_agreement_base64, get_qr_image_base64,
)


CONTRACT_SEARCH = [
    'code', 'manager',
    'client_company__client_name', 'client_company__tin_number', 'client_company__phone_number',
    'client_person__client_name', 'client_person__pinfl', 'client_person__tin_number', 'client_person__phone_number',
]


def _client_number(contract):
    """INN, or JSHSHIR for a client without INN."""
    if contract.client_company:
        return contract.client_company.tin_number or contract.client_company.pinfl_number_if_yatt or ''
    if contract.client_person:
        return contract.client_person.tin_number or contract.client_person.pinfl or ''
    return ''


@department_required
def index(request):
    contracts = ContractNew.objects.filter(deleted=False, partner=request.profile.department)

    start, end, period_error = requested_period(request)
    if period_error:
        messages.warning(request, _("Sana noto'g'ri. Kun, oy va yilni tekshiring."))
    if start:
        contracts = contracts.filter(created_date__gte=start)
    if end:
        contracts = contracts.filter(created_date__lte=end)

    query = request.GET.get('q', '').strip()
    for word in query.split():
        contracts = contracts.filter(Q(*[(f'{field}__icontains', word) for field in CONTRACT_SEARCH], _connector=Q.OR))

    filters = ContractNew.STATUS_FILTERS
    counts = contracts.aggregate(all=Count('id'), **{key: Count('id', filter=q) for key, q in filters.items()})
    status = request.GET.get('contract_status')
    if status in filters:
        contracts = contracts.filter(filters[status])
    else:
        status = 'all'
    contracts = contracts.select_related(
        'author', 'partner', 'client_company', 'client_person').order_by('-id')

    if request.GET.get('export') == 'xlsx':
        return xlsx_response(
            '%s-%s.xlsx' % (_('shartnomalar'), timezone.localdate()),
            [_('Raqami'), _('Sana'), _('Holati'), _('Mijoz'), _('INN / JSHSHIR'), _('Telefon'), _("Summa (so'm)"), _("shundan QQS 12% (so'm)"),
             _('Menejer'), _('Muallif'), _('Sotuvchi')],
            ([c.code, c.created_date, str(c.status_label), c.get_client_name(), _client_number(c), c.get_phone_number(),
              c.summ or 0, round((c.summ or 0) / 112 * 12), c.manager, c.author.username if c.author else '',
              c.partner.department_name] for c in contracts.iterator()),
            [10, 12, 15, 40, 17, 18, 18, 20, 20, 16, 30],
        )

    return render(request, "contracts/index.html", {
        "profile": request.profile,
        "page": paginate(request, contracts),
        "summ": contracts.order_by().aggregate(total=Sum('summ'))['total'],
        "query": query,
        "status": status,
        "tabs": [('all', _('Barchasi'), counts['all'], 'files')] + [
            (key, label, counts[key], icon) for key, (label, icon) in STATUS_TABS.items()],
        "start": start,
        "end": end,
        "presets": period_presets(),
        "is_filtered": bool(query or start or end or status != 'all'),
    })


# The tabs above the list, in this order.
STATUS_TABS = {
    ContractNew.OPEN: (pgettext_lazy("ko'plik", 'Ochiq'), 'clock'),
    ContractNew.CLOSED: (pgettext_lazy("ko'plik", 'Yopilgan'), 'check-circle'),
    ContractNew.CANCELED: (pgettext_lazy("ko'plik", 'Bekor qilingan'), 'x-circle'),
}
CREATE_TEMPLATES = {
    'company': 'contracts/create_contract_company.html',
    'yatt': 'contracts/create_contract_yatt.html',
    'person': 'contracts/create_contract_person.html',
}
SAVE_ERROR = gettext_lazy(
    "Ma'lumotlarni saqlab bo'lmadi: INN yoki JSHSHIR boshqa mijozga tegishli "
    "yoki maydonlardan biri noto'g'ri to'ldirilgan."
)


def _create_contract_view(request, kind):
    profile = request.profile
    if request.method == 'POST':
        try:
            contract = create_contract(request.user, profile.department, request.POST, kind)
        except (IntegrityError, DataError):
            messages.error(request, SAVE_ERROR)
            return redirect(request.path)
        return redirect('contracts:detail', pk=contract.pk)

    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile, "kind": kind, **_new_contract_context(request, profile, kind),
    })


def _product_options(products):
    return [{'id': p.pk, 'name': p.item_name or '', 'code': p.code or p.cypher_code or '', 'cost': p.default_cost}
            for p in products.order_by('item_name')]


def _item_rows(contract):
    return [{'id': ci.item_id, 'name': ci.item.item_name, 'cost': ci.cost, 'amount': ci.amount}
            for ci in contract.contract_items.select_related('item').order_by('pk')]


def _new_contract_context(request, profile, kind):
    """
    An empty form, or one filled from ?copy=<contract> (client and items) or
    ?client=<id> (client only).
    """
    context = {'rows': [{'amount': 1}]}
    model, name = (Client_Person, 'person') if kind == 'person' else (Client_company, 'client')
    source = request.GET.get('copy', '')
    client_id = request.GET.get('client', '')
    if source.isdigit():
        contract = ContractNew.objects.filter(pk=source, deleted=False).first()
        client = contract and (contract.client_person if kind == 'person' else contract.client_company)
        if client:
            context.update({name: client, 'rows': _item_rows(contract) or context['rows'], 'copied_from': contract})
    elif client_id.isdigit():
        context[name] = model.objects.filter(pk=client_id).first()

    used = [row['id'] for row in context['rows'] if row.get('id')]
    context['products'] = _product_options(Mahsulot.objects.filter(
        Q(deleted=False, category=profile.department.category) | Q(pk__in=used)))
    return context


def _edit_contract_view(request, pk, kind):
    profile = request.profile
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.done_deal:
        return redirect('contracts:detail', pk=contract.pk)

    if request.method == 'POST':
        try:
            update_contract(request.user, profile.department, contract, request.POST, kind)
        except (IntegrityError, DataError):
            messages.error(request, SAVE_ERROR)
            return redirect(request.path)
        messages.success(request, _("%(code)s-shartnoma saqlandi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)

    rows = _item_rows(contract)
    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile,
        "kind": kind,
        "contract": contract,
        "client": contract.client_company,
        "person": contract.client_person,
        "rows": rows or [{'amount': 1}],
        "products": _product_options(Mahsulot.objects.filter(Q(deleted=False) | Q(pk__in=[row['id'] for row in rows]))),
    })


@department_required
def create_contract_company(request):
    return _create_contract_view(request, 'company')


@department_required
def create_contract_yatt(request):
    return _create_contract_view(request, 'yatt')


@department_required
def create_contract_person(request):
    return _create_contract_view(request, 'person')


@department_required
def edit_contract_company(request, pk):
    return _edit_contract_view(request, pk, 'company')


@department_required
def edit_contract_person(request, pk):
    return _edit_contract_view(request, pk, 'person')


@require_POST
def resend_notification(request, pk):
    notification = get_object_or_404(
        Notification.objects.select_related('contract'), pk=pk, contract__deleted=False
    )
    if notification.status == Notification.FAILED:
        resend(notification)
        messages.success(request, _("Xabar navbatga qo'yildi va tez orada qayta yuboriladi."))
    return redirect('contracts:detail', pk=notification.contract_id)


@login_required
def contract_detail(request, pk):
    
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    # print(ContractNew.objects.filter(pk=pk))
        # Only fetch contracts that are not deleted
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    # Custom context paragraphs
    custom_contexts = ContractContext.objects.filter(
        contract=contract,
        deleted=False
    )

    context_dict = {}
    for o in custom_contexts:
        context_dict[(o.paragraph_number, o.key, o.value)] = o.paragraph_text    

    all_paragraph_numbers = sorted(contract.paragraph_numbers)
    paragraphs = []

    for para_num in all_paragraph_numbers:
        defaults = get_default_paragraph_text(para_num)
        # Get header
        header = context_dict.get((para_num, 'header', 1), defaults['header'][1])
        # Get all subparagraphs
        text_dict = {}
        for subkey, subval in defaults['text'].items():
            text_dict[subkey] = context_dict.get((para_num, 'text', subkey), subval)
        paragraphs.append({
            "number": para_num,
            "header": header,
            "text": text_dict,
        })

    
    sales = ContractItem.objects.filter(
        deleted=False,
        contract_id=contract.pk
    ).exclude(item='1').select_related('item')

    qr = None
    if contract.is_public and contract.public_token:
        qr = get_qr_image_base64(contract.pk)

    notifications = list(contract.notifications.order_by('pk'))
    client_kind = 'person' if contract.client_person else 'company'
    if contract.client_company and contract.client_company.pinfl_number_if_yatt:
        client_kind = 'yatt'

    last = max(all_paragraph_numbers)+1
    return render(request, "contracts/detail.html", {
        "notifications": notifications,
        "messages_sent": any(n.status == Notification.SENT for n in notifications),
        "messages_failed": any(n.status == Notification.FAILED for n in notifications),
        "agreements": contract.agreement.filter(deleted=False).order_by('pk'),
        "client_kind": client_kind,
        "profile": profile,
        "contract": contract,
        "sales": sales,
        "paragraphs": paragraphs,
        "qr": qr,
        "last":last
    })


@login_required
def contract_context(request, pk):

    profile = UserProfile.objects.select_related('user').get(user=request.user)
    # print(ContractNew.objects.filter(pk=pk))
        # Only fetch contracts that are not deleted
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    # Custom context paragraphs
    custom_contexts = ContractContext.objects.filter(
        contract=contract,
        deleted=False
    )
    context_dict = {}
    for o in custom_contexts:
        context_dict[(o.paragraph_number, o.key, o.value)] = o.paragraph_text    

    all_paragraph_numbers = sorted(contract.paragraph_numbers)
    paragraphs = []

    for para_num in all_paragraph_numbers:
        defaults = get_default_paragraph_text(para_num)
        # Get header
        header = context_dict.get((para_num, 'header', 1), defaults['header'][1])
        # Get all subparagraphs
        text_dict = {}
        for subkey, subval in defaults['text'].items():
            text_dict[subkey] = context_dict.get((para_num, 'text', subkey), subval)
        paragraphs.append({
            "number": para_num,
            "header": header,
            "text": text_dict,
        })


    return render(request, "contracts/context.html", {
        "profile": profile,
        "contract": contract,
        "paragraphs": paragraphs,
        "all_paragraph_numbers": all_paragraph_numbers,

    })

@login_required
def contract_paragraph_text(request, pk, num):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)

    # Gather all overrides for this contract & paragraph
    custom_contexts = ContractContext.objects.filter(contract=contract, paragraph_number=num, deleted=False)
    context_dict = {}
    for o in custom_contexts:
        context_dict[(o.key, o.value)] = o.paragraph_text

    # Get default structure
    defaults = get_default_paragraph_text(num)
    # Prepare unified data
    paragraph = {
        "number": num,
        "header": context_dict.get(('header', 1), defaults['header'][1]),
        "clauses": [
            {"key": subkey, "number": f"{num}.{subkey}", "text": context_dict.get(('text', subkey), subval)}
            for subkey, subval in defaults['text'].items()
        ],
    }

    return render(request, "contracts/context_paragraph_edit.html", {
        "profile": profile,
        "contract": contract,
        "paragraph_num": num,
        "paragraph": paragraph,  # now you have all fields for editing
    })

@require_POST
def save_context_text(request):
    pk = request.POST.get('id')
    num = int(request.POST.get('num'))  # Make sure this is an int

    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)

    # Get defaults
    defaults = get_default_paragraph_text(num)
    default_header = defaults['header'][1]
    default_texts = defaults['text']

    # --- Handle header ---
    header = request.POST.get('header', '').strip()
    if header != default_header:
        # Save/update custom header
        obj, created = ContractContext.objects.update_or_create(
            contract=contract,
            paragraph_number=num,
            key='header',
            value=1,
            defaults={'paragraph_text': header, 'deleted': False}
        )
    else:
        # If a custom header exists, but now matches default, delete it
        ContractContext.objects.filter(
            contract=contract,
            paragraph_number=num,
            key='header',
            value=1,
            deleted=False
        ).delete()

    # --- Handle subparagraphs ---
    for subkey, default_value in default_texts.items():
        field_name = f'text_{subkey}'
        posted_value = clean_clause(request.POST.get(field_name, ''))
        if posted_value != clean_clause(default_value):
            # Save/update custom subparagraph
            obj, created = ContractContext.objects.update_or_create(
                contract=contract,
                paragraph_number=num,
                key='text',
                value=subkey,
                defaults={'paragraph_text': posted_value, 'deleted': False}
            )
        else:
            # If a custom exists, but now matches default, delete it
            ContractContext.objects.filter(
                contract=contract,
                paragraph_number=num,
                key='text',
                value=subkey,
                deleted=False
            ).delete()

    messages.success(request, _("Band saqlandi."))
    return redirect('contracts:context', pk=contract.pk)


@login_required
def new_context(request, pk):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)

    # Find the next available paragraph number
    num = max(contract.paragraph_numbers) + 1 if contract.paragraph_numbers else 1

    if request.method == 'POST':
        header = request.POST.get('header', '')
        text = request.POST.get('text')
        
        header = header.strip()
        text = clean_clause(text)
        
        # Save header row
        header_obj = ContractContext.objects.create(
            contract=contract,
            paragraph_number=num,
            key='header',
            value=1,
            paragraph_text=header,
            deleted=False
        )
        
        # Save first subparagraph row (value=1 by default for a new paragraph)
        text_obj = ContractContext.objects.create(
            contract=contract,
            paragraph_number=num,
            key='text',
            value=1,
            paragraph_text=text,
            deleted=False
        )
        # Update the contract's paragraph_numbers array
        if num not in contract.paragraph_numbers:
            contract.paragraph_numbers.append(num)
            contract.save()

        if header_obj and text_obj:
            messages.success(request, _("Yangi band qo'shildi."))
        else:
            messages.warning(request, _("Yangi band saqlanmadi."))
        return redirect('contracts:context', pk=contract.pk)
   
    return render(request, "contracts/create_new_context.html", {
        "profile": profile,
        "contract": contract,
        "paragraph_num": num,
    })

@require_POST
def delete_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.done_deal == True:
        messages.warning(request, _("%(code)s-shartnoma yopilgan, uni o'chirib bo'lmaydi.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    contract.deleted = True
    contract.save()
    log_activity(request.user, 'delete', contract)
    messages.success(request, _("%(code)s-shartnoma o'chirildi.") % {'code': contract.code})
    return redirect('contracts:index')
# You can also use messages.warning, messages.info, or messages.error.

    

@require_POST
def close_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.deleted == True:
        messages.error(request, _("%(code)s-shartnoma o'chirilgan.") % {'code': contract.code})
        return redirect('contracts:index')
    contract.done_deal = True
    contract.save()
    log_activity(request.user, 'edit', contract)
    messages.success(request, _("%(code)s-shartnoma yopildi.") % {'code': contract.code})
    notify_contract_status(contract, "muvaffaqiyatli tasdiqlandi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.

@require_POST
def cancel_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.canceled == True:
        messages.error(request, _("%(code)s-shartnoma avval bekor qilingan.") % {'code': contract.code})
        return redirect('contracts:detail', pk=contract.pk)
    contract.canceled = True
    contract.save()

    log_activity(request.user, 'edit', contract)
    messages.success(request, _("%(code)s-shartnoma bekor qilindi.") % {'code': contract.code})
    notify_contract_status(contract, "bekor qilindi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.


@login_required
def make_public_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    contract.is_public = True
    contract.save()
    log_activity(request.user, 'edit', contract)
    messages.info(request, _("%(code)s-shartnoma uchun QR kod yaratildi. PDF va Word tayyor.") % {'code': contract.code})
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.

@login_required
def contract_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return generate_contract_pdf(contract.pk)

@login_required
def contract_docx_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return generate_contract_docx(contract.pk)

def contract_canceled_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    # The QR code printed on this document leads the client here, so a canceled
    # contract opens without a login, like the contract itself.
    if not contract.canceled and not request.user.is_authenticated:
        return redirect_to_login(request.path)
    return generate_contract_canceled_pdf(contract.pk)

@csrf_exempt
def public_contract_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    if not contract.is_public:
        return HttpResponse(_("Ushbu shartnoma ommaviy ko‘rinishda emas."), status=403)
    return generate_contract_pdf(contract.pk)

@login_required
def add_additional_view(request, pk):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    subparagraphs_to_edit = []

    if not request.POST.getlist('items[]'):
        messages.warning(request, _("Qo'shimcha kelishuv uchun kamida bitta bandni tanlang."))
        return redirect('contracts:detail', pk=contract.pk)

    if request.method == "POST":
        selected_items = request.POST.getlist('items[]')
        selected_subparagraphs = []
        for val in selected_items:
            para_num, subkey = map(int, val.split('-'))
            selected_subparagraphs.append((para_num, subkey))

        # Get custom and default text for each selected subparagraph
        for para_num, subkey in selected_subparagraphs:
            # First, try to find custom override
            ctx = ContractContext.objects.filter(
                contract=contract,
                paragraph_number=para_num,
                key='text',
                value=subkey,
                deleted=False
            ).first()
            if ctx:
                text = ctx.paragraph_text
            else:
                # Fallback to default
                defaults = get_default_paragraph_text(para_num)
                text = defaults['text'].get(subkey, "")

            subparagraphs_to_edit.append({
                "key": f"{para_num}_{subkey}",
                "number": f"{para_num}.{subkey}",
                "text": text,
            })

    return render(request, "contracts/create_new_additional.html", {
        "profile": profile,
        "contract": contract,
        "subparagraphs_to_edit": subparagraphs_to_edit,
    })


@login_required
def save_additional_view(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    if request.method != 'POST':
        return redirect('contracts:detail', pk=contract.pk)

    clauses = []
    for key, value in request.POST.items():
        match = re.fullmatch(r'text_(\d+)_(\d+)', key)
        text = clean_clause(value) if match else ''
        if text:
            clauses.append((f"{match[1]}.{match[2]}", text))
    if not clauses:
        messages.warning(request, _("Kelishuv saqlanmadi: bandlar matni bo'sh."))
        return redirect('contracts:detail', pk=contract.pk)

    with transaction.atomic():
        latest = Agreement.objects.filter(contract=contract).order_by('-id').first()
        agreement = Agreement.objects.create(contract=contract, code=(latest.code or 0) + 1 if latest else 1)
        AgreementContext.objects.bulk_create([
            AgreementContext(agreement_num=agreement, paragraph_number=number, paragraph_text=text)
            for number, text in clauses
        ])
    messages.success(request, _("Qo'shimcha kelishuv saqlandi."))
    return redirect('contracts:additional', pk=contract.pk, num=agreement.pk)


@login_required
def additional_view(request, pk, num):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    context_of_additional = AgreementContext.objects.filter(agreement_num=additional, deleted=False)

    qr = None
    if contract.public_token and additional.is_public:
        qr = get_qr_agreement_base64(contract.pk, additional.pk)

    return render(request, "contracts/additional_agreement.html", {
        "profile": profile,
        "contract": contract,
        "additional": additional,
        "context": context_of_additional,
        "qr": qr
    })

@login_required
def agreement_pdf_view(request, token, num):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    return generate_agreement_pdf(contract.pk, additional.pk)

@csrf_exempt
def public_agreement_pdf_view(request, token, num):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    if not additional.is_public:
        return HttpResponse(_("Ushbu shartnoma ommaviy ko‘rinishda emas."), status=403)
    return generate_agreement_pdf(contract.pk, additional.pk)


@login_required
def make_public_agreement(request, pk, num):
    contract = get_object_or_404(ContractNew, pk=pk)
    if not contract.is_public:
        contract.is_public = True
        contract.save()

    additional = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    additional.is_public = True
    additional.save()

    messages.success(request, _("%(code)s-kelishuv uchun QR kod yaratildi. PDF tayyor.") % {'code': additional.code})
    return redirect('contracts:additional', pk=contract.pk, num=additional.pk)
# You can also use messages.warning, messages.info, or messages.error.