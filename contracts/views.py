from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DataError, IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from products.models import Mahsulot
from users.decorators import department_required
from users.models import UserProfile
from .models import (
    Agreement, AgreementContext, ContractContext, ContractItem, ContractNew, Notification,
)
from .notifications import notify_contract_status, resend
from .services import create_contract, log_activity, update_contract
from .utils import (
    clean_html_text, generate_agreement_pdf, generate_contract_canceled_pdf,
    generate_contract_docx, generate_contract_pdf, get_default_paragraph_text,
    get_qr_agreement_base64, get_qr_image_base64,
)


@department_required
def index(request): 
    profile = request.profile
    contracts = ContractNew.objects.filter(
        deleted=False, partner=profile.department
    ).select_related('author', 'partner', 'client_company', 'client_person')

    date_range = request.GET.get("date_range")
    if date_range:
        try:
            parts = [s.strip() for s in date_range.split("to")]
            if len(parts) == 2:
                start_date = parse_date(parts[0])
                end_date = parse_date(parts[1])
            elif len(parts) == 1:
                start_date = end_date = parse_date(parts[0])
            else:
                start_date = end_date = None

            if start_date and end_date:
                # include the end_date fully by adding one day and using __lt
                contracts = contracts.filter(created_date__gte=start_date, created_date__lt=end_date + timedelta(days=1))
            else:
                messages.warning(request, "Sanani tanlashda xatolik. Iltimos, to‘g‘ri formatda kiriting.")
        except Exception:
            messages.warning(request, "Sanani tanlashda xatolik. Iltimos, to‘g‘ri formatda kiriting.")    
        # --- Contract Status filter ---
    contract_status = request.GET.get("contract_status")
    if contract_status == "closed":
        contracts = contracts.filter(done_deal=True)
    elif contract_status == "open":
        contracts = contracts.filter(done_deal=False)
    # "all" or None shows everything
    
    # Order and limit
    contracts = contracts.order_by('-id')[:200]

    return render(request, "contracts/index.html", {
        "profile": profile,
        "contracts": contracts
    })


CREATE_TEMPLATES = {
    'company': 'contracts/create_contract_company.html',
    'yatt': 'contracts/create_contract_yatt.html',
    'person': 'contracts/create_contract_person.html',
}
SAVE_ERROR = (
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

    items = Mahsulot.objects.filter(
        deleted=False, category=profile.department.category
    ).order_by('item_name')
    return render(request, CREATE_TEMPLATES[kind], {"profile": profile, "items": items})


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
        return redirect('contracts:detail', pk=contract.pk)

    return render(request, CREATE_TEMPLATES[kind], {
        "profile": profile,
        "contract": contract,
        "client": contract.client_company,
        "person": contract.client_person,
        "items": Mahsulot.objects.filter(deleted=False).order_by('item_name'),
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
        messages.success(request, "Xabar qayta yuborish uchun navbatga qo'yildi.")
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

    last = max(all_paragraph_numbers)+1
    return render(request, "contracts/detail.html", {
        "notifications": contract.notifications.order_by('pk'),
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
        "text": {},
    }
    for subkey, subval in defaults['text'].items():
        paragraph["text"][subkey] = context_dict.get(('text', subkey), subval)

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
        posted_value = request.POST.get(field_name, '').strip()
        posted_value = clean_html_text(posted_value)
        if posted_value != clean_html_text(default_value):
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

    messages.success(request, "Paragraf saqlandi!")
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
        
        header = clean_html_text(header)
        text = clean_html_text(text)        
        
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
            messages.success(request, "Yangi paragraf saqlandi!")
        else:
            messages.warning(request, "Yangi paragraf saqlanmadi!")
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
        messages.warning(request, f"Shartnoma {contract.code} muvaffaqiyatli yopilgan. Uni o'chirolmaysiz")
        return redirect('contracts:detail', pk=contract.pk)
    contract.deleted = True
    contract.save()
    log_activity(request.user, 'delete', contract)
    messages.warning(request, f"Shartnoma {contract.code} muvaffaqiyatli o'chirildi.")
    return redirect('contracts:index')
# You can also use messages.warning, messages.info, or messages.error.

    

@require_POST
def close_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.deleted == True:
        messages.error(request, f"Shartnoma {contract.code} o'chirilgan!")
        return redirect('contracts:index')
    contract.done_deal = True
    contract.save()
    log_activity(request.user, 'edit', contract)
    messages.success(request, f"Shartnoma {contract.code} muvaffaqiyatli imzolandi.")
    notify_contract_status(contract, "muvaffaqiyatli tasdiqlandi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.

@require_POST
def cancel_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    if contract.canceled == True:
        messages.error(request, f"Shartnoma {contract.code} allaqachon bekor qilingan!")
        return redirect('contracts:detail', pk=contract.pk)
    contract.canceled = True
    contract.save()

    messages.warning(request, f"Shartnoma {contract.code} bekor qilindi.")
    notify_contract_status(contract, "bekor qilindi")
    return redirect('contracts:detail', pk=contract.pk)
# You can also use messages.warning, messages.info, or messages.error.


@login_required
def make_public_contract(request, pk):
    contract = get_object_or_404(ContractNew, pk=pk)
    contract.is_public = True
    contract.save()
    log_activity(request.user, 'edit', contract)
    messages.info(request, f"Shartnoma {contract.code} uchun QR kod yaratildi.")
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

@login_required
def contract_canceled_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    return generate_contract_canceled_pdf(contract.pk)

@csrf_exempt
def public_contract_pdf_view(request, token):
    contract = get_object_or_404(ContractNew, public_token=token, is_public=True, deleted=False)
    if not contract.is_public:
        return HttpResponse("Ushbu shartnoma ommaviy ko‘rinishda emas.", status=403)
    return generate_contract_pdf(contract.pk)

@login_required
def add_additional_view(request, pk):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    subparagraphs_to_edit = []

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
                "paragraph_number": para_num,
                "subkey": subkey,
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

    if request.method == 'POST':
        code = 1
        agreement = Agreement.objects.filter(contract=contract).order_by('-id').first()
        if agreement:
            try:
                code = int(agreement.code or 0) + 1
            except (TypeError, ValueError):
                code = 1

        agreement = Agreement.objects.create(contract=contract, code=code)
        saved = False
        for key in request.POST:
            if key.startswith('text_'):
                _, para_num, subkey = key.split('_')
                paragraph_number = f"{para_num}.{subkey}"
                paragraph_text = request.POST.get(key, '').strip()

                if paragraph_text:
                    paragraph_text = clean_html_text(paragraph_text)
                    AgreementContext.objects.create(
                        agreement_num= agreement,
                        paragraph_number = paragraph_number,
                        paragraph_text = paragraph_text,
                        deleted = False
                    )
                    saved = True                    

        if saved:
            messages.success(request, "Qo'shimcha shartnoma bandlari saqlandi!")
        else:
            messages.warning(request, "Hech qanday band saqlanmadi!")

        return redirect('contracts:additional', pk=contract.pk, num=agreement.pk)
    return redirect('contracts:detail', pk=contract.pk)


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
        return HttpResponse("Ushbu shartnoma ommaviy ko‘rinishda emas.", status=403)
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

    messages.success(request, f"Shartnoma {contract.code}ning {additional.pk}-qo'shimcha kelishuvi uchun QR kod yaratildi.")
    return redirect('contracts:additional', pk=contract.pk, num=additional.pk)
# You can also use messages.warning, messages.info, or messages.error.