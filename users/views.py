import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models.functions import TruncMonth
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _, pgettext
from .decorators import department_required, is_superadmin
from .forms import PasswordForm
from .listing import paginate, xlsx_response
from .saving import own_address, page_before, save_checked
from .templatetags.ui import CLIENT_KINDS
from .models import UserProfile, Client_company, Client_Person, Department
from contracts.activity import describe
from contracts.agreements import goods_sold
from contracts.models import ContractNew, ActivityLog
from products.models import Mahsulot
from . import lookup
from django.http import JsonResponse
from django.core.exceptions import PermissionDenied
from django.contrib.auth import get_user_model

User = get_user_model()

def _last_months(count):
    """First day of each of the last `count` months, oldest first."""
    month = timezone.localdate().replace(day=1)
    months = [month]
    while len(months) < count:
        month = (month - timedelta(days=1)).replace(day=1)
        months.append(month)
    return months[::-1]


@department_required
def index(request):
    """Dashboard: the selected department, or every department with ?scope=all."""
    profile = request.profile
    everyone = request.GET.get('scope') == 'all'
    shown = profile.department_ids() if everyone else [profile.department_id]  # None: every department
    contracts = ContractNew.objects.filter(deleted=False)
    if shown is not None:
        contracts = contracts.filter(partner__in=shown)

    months = _last_months(6)
    this_month = Q(created_date__gte=months[-1])
    last_month = Q(created_date__gte=months[-2], created_date__lt=months[-1])
    status = ContractNew.STATUS_FILTERS
    closed = status[ContractNew.CLOSED]
    totals = contracts.aggregate(
        count=Count('id'),
        month_count=Count('id', filter=this_month),
        month_summ=Sum(ContractNew.CURRENT_SUMM, filter=this_month & Q(canceled=False)),
        last_month_count=Count('id', filter=last_month),
        open_count=Count('id', filter=status[ContractNew.OPEN]),
        open_summ=Sum(ContractNew.CURRENT_SUMM, filter=status[ContractNew.OPEN]),
        closed_count=Count('id', filter=closed),
        closed_summ=Sum(ContractNew.CURRENT_SUMM, filter=closed),
        # Company and person ids come from different tables, so count them apart.
        companies=Count('client_company', distinct=True, filter=closed),
        persons=Count('client_person', distinct=True, filter=closed),
    )

    by_month = {
        row['month']: row for row in
        contracts.filter(created_date__gte=months[0])
        .annotate(month=TruncMonth('created_date')).values('month')
        .annotate(summ=Sum(ContractNew.CURRENT_SUMM, filter=Q(canceled=False)),
                  **{name: Count('id', filter=condition) for name, condition in status.items()})
    }
    empty = {'summ': 0, **{name: 0 for name in status}}
    monthly = [{'month': month, **{**empty, **by_month.get(month, {})}} for month in months]
    tallest = max(sum(row[name] for name in status) for row in monthly) or 1
    for row in monthly:
        row['total'] = sum(row[name] for name in status)
        row['height'] = round(row['total'] / tallest * 100, 1)
        row['look'] = row['month'].month % 6  # a month keeps the colour of its tower, and neighbours differ
        row['last_day'] = (row['month'] + timedelta(days=31)).replace(day=1) - timedelta(days=1)

    goods = goods_sold(shown, since=months[0])
    sold = {'pieces': sum(row['all_pieces'] for row in goods), 'kinds': len(set().union(*(row['items'] for row in goods)))}
    top_products = sorted((row for row in goods if row['recent']), key=lambda row: row['summ'], reverse=True)[:5]
    best = max((row['summ'] for row in top_products), default=0) or 1
    for row in top_products:
        row['width'] = round(row['summ'] / best * 100, 1)

    sees_log = is_superadmin(request.user)
    logs = ActivityLog.objects.filter(event__in=['create', 'edit', 'delete', 'close', 'cancel', 'restore', 'archive'])
    if shown is not None:
        logs = logs.filter(department__in=shown)
    logs = describe(logs.select_related('author', 'content_type').order_by('-pk')[:8]) if sees_log else []

    return render(request, "users/index.html", {
        "profile": profile,
        "everyone": everyone,
        "totals": totals,
        "sold": sold,
        "customers": totals['companies'] + totals['persons'],
        "monthly": monthly,
        "tallest": tallest,
        "top_products": top_products,
        "recent": contracts.select_related('client_company', 'client_person', 'partner', 'goods_agreement').defer('sections').order_by('-id')[:8],
        "sees_log": sees_log,
        "logs": logs,
    })


def _page_after_login(request):
    """The page that asked for the login, or None."""
    return own_address(request, request.POST.get('next') or request.GET.get('next') or '')


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_page_after_login(request) or "users:choose_department")

    if request.method == "POST":
        username_post = request.POST.get("username", "")
        password_post = request.POST.get("password", "")
        remember = request.POST.get('remember_me')   
        user = authenticate(request, username = username_post, password = password_post)
        if user is not None:
            login(request, user)
            if remember:
                request.session.set_expiry(1209600)  # 2 weeks
            else:
                request.session.set_expiry(0)  # until the browser is closed

            return redirect(_page_after_login(request) or "users:choose_department")
        else:
            return render(request, "users/pages-login.html", {
                "message": _("Login yoki parol noto'g'ri"),
                "username": username_post,
                "next": _page_after_login(request),
            })
    return render(request, "users/pages-login.html", {"next": _page_after_login(request)})

def logout_view(request):
    logout(request)
    return redirect("users:login")


@login_required
def choose_department(request):
    if request.user.is_superuser:
        # `createsuperuser` makes no profile, and without one no page opens.
        profile = UserProfile.objects.get_or_create(user=request.user, defaults={'role': 'superadmin'})[0]
    else:
        profile = get_object_or_404(UserProfile, user=request.user)

    error = None
    if request.method == 'POST':
        pk = request.POST.get('department', '')
        if pk.isdecimal():
            profile.department = get_object_or_404(profile.allowed_departments(), pk=pk)
            profile.save()
            return redirect('users:index')
        error = _("Iltimos, tashkilotni tanlang.")

    return render(request, "users/choose_department.html", {
        "profile": profile,
        "departments": profile.allowed_departments().order_by('department_name'),
        "error": error,
    })


@login_required
def user_profile(request):
    profile = get_object_or_404(UserProfile, user=request.user)
    return render(request, "users/users-profile.html", {
        "profile": profile
    })

@login_required
def save_profile(request):
    if request.method == "POST":
        user_id = request.POST.get("id")
        if str(request.user.id) != user_id:
            messages.error(request, _("Bu profilni o'zgartirishga ruxsatingiz yo'q."))
            return redirect("users:user_profile")
        
        if user_id:
            profile = get_object_or_404(UserProfile, user__id=user_id)

            # ✅ Update user fields
            profile.user.first_name = request.POST.get("first_name", "").strip()
            profile.user.last_name = request.POST.get("last_name", "").strip()
            profile.user.email = request.POST.get("email", "").strip()
            profile.phone = request.POST.get("phone", "").strip()
            if save_checked(request, profile.user, profile):
                messages.success(request, _("Ma'lumotlar saqlandi."))
        else:
            messages.error(request, _("Foydalanuvchi topilmadi."))

    return redirect("users:user_profile")


@login_required
def save_password(request):
    if request.method == "POST":
        user_id = request.POST.get("id")
        
        if str(request.user.id) != user_id:
            messages.error(request, _("Bu profilni o'zgartirishga ruxsatingiz yo'q."))
            return redirect("users:user_profile")

        user = get_object_or_404(User, id=user_id)

        # Form data
        current_password = request.POST.get("password", "").strip()
        new_password = request.POST.get("newpassword", "").strip()
        re_new_password = request.POST.get("renewpassword", "").strip()

        # Check current password
        if not user.check_password(current_password):
            messages.error(request, _("Joriy parol noto'g'ri."))
            return redirect("users:user_profile")

        if not new_password:
            messages.error(request, _("Yangi parolni kiriting."))
            return redirect("users:user_profile")

        # Check new passwords match
        if new_password != re_new_password:
            messages.error(request, _("Yangi parollar bir xil emas."))
            return redirect("users:user_profile")

        form = PasswordForm({'password': new_password}, user=user)
        if not form.is_valid():
            messages.error(request, ' '.join(form.errors['password']))
            return redirect("users:user_profile")

        # Set new password
        user.set_password(new_password)
        user.save()
        update_session_auth_hash(request, user)  # stay logged in

        messages.success(request, _("Parol yangilandi."))

    return redirect("users:user_profile")


CLIENT_SEARCH = {
    Client_company: ['client_name', 'tin_number', 'pinfl_number_if_yatt', 'phone_number', 'head_of_company'],
    Client_Person: ['client_name', 'pinfl', 'tin_number', 'phone_number', 'passport_number'],
}


def search_clients(model, query):
    """Every word must be found in one of the fields: 'karimov 90' works."""
    clients = model.objects.all()
    for word in query.split():
        clients = clients.filter(
            Q(*[(f'{field}__icontains', word) for field in CLIENT_SEARCH[model]], _connector=Q.OR))
    return clients


def _client_list(request, model, contracts_name, template, export_columns):
    # tin_number and pinfl_number are the parameters of older links.
    query = (request.GET.get('q') or request.GET.get('tin_number') or request.GET.get('pinfl_number') or '').strip()
    clients = search_clients(model, query)
    counts = clients.aggregate(all=Count('id'), true=Count('id', filter=Q(verified=True)))
    counts['false'] = counts['all'] - counts['true']

    verified = request.GET.get('verified_status')
    if verified not in ('true', 'false'):
        verified = 'all'
    else:
        clients = clients.filter(verified=verified == 'true')
    clients = clients.order_by('-id')

    if request.GET.get('export') == 'xlsx':
        headers, widths, row = export_columns
        return xlsx_response('%s-%s.xlsx' % (_('mijozlar'), timezone.localdate()), headers, map(row, clients.iterator()), widths)

    clients = clients.annotate(contract_count=Count(
        contracts_name, filter=Q(**{f'{contracts_name}__deleted': False})))
    return render(request, template, {
        "page": paginate(request, clients, count=counts[verified]),
        "query": query,
        "verified_status": verified,
        "tabs": [('all', _('Barchasi'), counts['all']), ('true', pgettext("ko'plik", 'Tekshirilgan'), counts['true']),
                 ('false', pgettext("ko'plik", 'Tekshirilmagan'), counts['false'])],
    })


@login_required
def client_person(request):
    verified = {True: _('Ha'), False: _("Yo'q")}
    return _client_list(request, Client_Person, 'contracts_as_person', "users/person.html", (
        [_('F.I.O'), _('JSHSHIR'), _('INN'), _('Pasport'), _('Telefon'), 'Email', _('Manzil'), _('Tekshirilgan')],
        [38, 18, 14, 14, 18, 28, 44, 14],
        lambda p: [p.client_name, p.pinfl, p.tin_number, p.passport_number, p.phone_number, p.email,
                   p.address, verified[p.verified]],
    ))


@login_required
def client_company(request):
    verified = {True: _('Ha'), False: _("Yo'q")}
    kinds = {'yatt': _('YATT'), 'company': _('Yuridik shaxs')}
    return _client_list(request, Client_company, 'contracts_as_company', "users/company.html", (
        [_('Nomi'), _('Turi'), _('INN'), _('JSHSHIR (YATT)'), _('Direktor'), _('Telefon'), 'Email', _('Hisob raqami'), _('MFO'),
         _('Bank'), _('Manzil'), _('Tekshirilgan')],
        [40, 14, 14, 18, 32, 18, 28, 26, 9, 34, 44, 14],
        lambda c: [c.client_name, kinds[c.kind], c.tin_number,
                   c.pinfl_number_if_yatt, c.head_of_company, c.phone_number, c.email, c.account_number, c.mfo,
                   c.bank_address, c.address, verified[c.verified]],
    ))


@login_required
def search_client_options(request):
    """Existing clients for the picker on the contract form. ?kind= company, yatt, person or any (company or YATT)."""
    kind, query = request.GET.get('kind'), request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse({'results': []})
    clients = search_clients(Client_Person if kind == 'person' else Client_company, query)
    if kind == 'yatt':
        clients = clients.filter(pinfl_number_if_yatt__gt='')
    elif kind == 'company':
        clients = clients.exclude(pinfl_number_if_yatt__gt='')
    return JsonResponse({'results': [{
        'id': client.pk,
        'kind': client.kind,
        'icon': CLIENT_KINDS[client.kind][0],
        'name': client.client_name or '',
        'tin': client.tin_number or '',
        'pinfl': (client.pinfl if kind == 'person' else client.pinfl_number_if_yatt) or '',
        'phone': client.phone_number or '',
    } for client in clients.order_by('client_name')[:10]]})


@department_required
def global_search(request):
    """The search box at the top of every page."""
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'results': []})

    results = []
    contracts = (
        ContractNew.objects
        .filter(deleted=False, partner=request.profile.department)
        .filter(Q(code__istartswith=query) | Q(client_company__client_name__icontains=query)
                | Q(client_person__client_name__icontains=query))
        .select_related('client_company', 'client_person').defer('sections').order_by('-id')[:6]
    )
    for contract in contracts:
        results.append({
            'group': _('Shartnomalar'), 'icon': 'file-earmark-text',
            'title': f"№ {contract.code}", 'text': contract.get_client_name() or '',
            'note': contract.status_label, 'url': reverse('contracts:detail', args=[contract.pk]),
        })
    if len(query) >= 2:
        for company in search_clients(Client_company, query).order_by('client_name')[:5]:
            results.append({
                'group': _('Yuridik shaxs va YATT'), 'icon': CLIENT_KINDS[company.kind][0], 'kind': company.kind,
                'title': company.client_name or '', 'text': '%s %s' % (_('INN'), company.tin_number) if company.tin_number else '',
                'note': company.phone_number or '', 'url': reverse('users:edit_client_company', args=[company.pk]),
            })
        for person in search_clients(Client_Person, query).order_by('client_name')[:5]:
            results.append({
                'group': _('Jismoniy shaxslar'), 'icon': CLIENT_KINDS['person'][0], 'kind': 'person',
                'title': person.client_name or '', 'text': '%s %s' % (_('JSHSHIR'), person.pinfl),
                'note': person.phone_number or '', 'url': reverse('users:edit_client_person', args=[person.pk]),
            })
        products = Mahsulot.objects.filter(
            Q(item_name__icontains=query) | Q(code__icontains=query) | Q(cypher_code__icontains=query),
            deleted=False, category=request.profile.department.category)
        for product in products.order_by('item_name')[:5]:
            results.append({
                'group': _('Mahsulotlar'), 'icon': 'box-seam',
                'title': product.item_name or '', 'text': product.code or '',
                'note': '', 'url': reverse('products:edit', args=[product.pk]),
            })
    return JsonResponse({'results': results})


@login_required
def create_client_person(request):

    profile = get_object_or_404(UserProfile, user=request.user)

    return render(request, "users/add_person.html", {
        "profile": profile
    }) 

@login_required
def create_client_yatt(request):
    
    profile = get_object_or_404(UserProfile, user=request.user)

    return render(request, "users/add_yatt.html", {
        "profile": profile
    }) 

def _save_client(request, client):
    return save_checked(request, client, taken=_("Saqlanmadi: bu INN yoki JSHSHIR boshqa mijozga tegishli."))


@login_required
def save_client_person(request):
    if request.method == "POST":
        person_id = request.POST.get("person_id")
        pinfl = request.POST.get("pinfl", "").strip()  # primary lookup now
        tin = request.POST.get("tin_number") or None

        if person_id:
            # Editing existing person
            person = get_object_or_404(Client_Person, pk=person_id)
            created = False
        elif not pinfl:  # else two persons without it would be one
            messages.error(request, _("JSHSHIRni kiriting."))
            return redirect(page_before(request, "users:client_person"))
        else:
            # Try to find by PINFL only (primary unique field)
            person = Client_Person.objects.filter(pinfl=pinfl).first()
            if person:
                created = False
            else:
                person = Client_Person(pinfl=pinfl)
                created = True

        # Update or set all fields
        person.tin_number = tin
        person.client_name = request.POST.get("client_name")
        person.address = request.POST.get("address")
        person.passport_number = request.POST.get("passport_number")
        person.phone_number = request.POST.get("phone_number")
        person.email = request.POST.get("email")
        person.head_of_company = request.POST.get("head_of_company")
        person.verified = request.POST.get("verified") == "true"

        if not _save_client(request, person):
            return redirect(page_before(request, "users:client_person"))

        if created:
            messages.success(request, _("Yangi mijoz saqlandi."))
        else:
            messages.info(request, _("Mijoz ma'lumotlari yangilandi."))

    return redirect("users:client_person")
    
@login_required
def edit_client_person(request, pk):
    profile = get_object_or_404(UserProfile, user=request.user)
    person = get_object_or_404(Client_Person, pk=pk)
    contracts = ContractNew.objects.filter(client_person=person, partner=profile.department, deleted=False).select_related('goods_agreement').defer('sections').prefetch_related('agreement').order_by('-id')

    return render(request, "users/add_person.html", {
        "profile": profile,
        "person": person,
        "record": person,
        "contracts": contracts
        })


@login_required
def create_client_company(request):

    profile = get_object_or_404(UserProfile, user=request.user)

    return render(request, "users/add_company.html", {
        "profile": profile
    }) 

@login_required
def save_client_company(request):
    if request.method == "POST":
        client_id = request.POST.get("client_id")
        tin = request.POST.get("tin_number") or None
        yatt_pinfl = request.POST.get("pinfl_number") or None

        if client_id:
            client = get_object_or_404(Client_company, pk=client_id)
        else:
            client = Client_company.objects.filter(tin_number=tin).first() if tin else None
            if client is None and yatt_pinfl:  # a YATT that had no INN until now, or has none
                client = Client_company.objects.filter(pinfl_number_if_yatt=yatt_pinfl).first()
            client = client or Client_company(tin_number=tin)
        created = client.pk is None

        # ✅ Update fields
        client.tin_number = tin
        client.client_name = request.POST.get("client_name")
        client.address = request.POST.get("address")
        client.account_number = request.POST.get("account_number")
        client.bank_address = request.POST.get("bank_address")
        client.mfo = request.POST.get("mfo")
        client.phone_number = request.POST.get("phone_number")
        client.email = request.POST.get("email")
        client.head_of_company = request.POST.get("head_of_company")
        client.verified = request.POST.get("verified") == "true"

        # ✅ NEW: store JSHSHIR for YATT
        pinfl = request.POST.get("pinfl_number")
        passport_series = request.POST.get("passport_series")
        if pinfl:
            client.pinfl_number_if_yatt = pinfl
            client.passport_series_number_if_yatt = passport_series
        if not _save_client(request, client):
            return redirect(page_before(request, "users:client_company"))

        if created:
            messages.success(request, _("Yangi mijoz saqlandi."))
        else:
            messages.info(request, _("Mijoz ma'lumotlari yangilandi."))

    return redirect("users:client_company")


@login_required
def edit_client_company(request, pk):
    profile = get_object_or_404(UserProfile, user=request.user)
    client = get_object_or_404(Client_company, pk=pk)
    contracts = ContractNew.objects.filter(client_company=client, partner=profile.department, deleted=False).select_related('goods_agreement').defer('sections').prefetch_related('agreement').order_by('-id')
    template = "users/add_yatt.html" if client.pinfl_number_if_yatt else "users/add_company.html"
    return render(request, template, {
        "profile": profile,
        "client": client,
        "record": client,
        "contracts": contracts,
    })

@login_required
def fetch_company_data(request):
    """Form fields filled from soliq.uz and Didox. See users/lookup.py."""
    pinfl = request.GET.get('pinfl', '').strip()
    passport = request.GET.get('passport_series', '').strip()
    tin = request.GET.get('tin', '').strip()
    kind = 'person' if request.GET.get('kind') == 'person' else 'yatt'

    try:
        if re.fullmatch(r'\d{14}', pinfl) and re.fullmatch(r'([A-Za-z]{2}\d{7})?', passport):
            return JsonResponse(lookup.find(kind, pinfl, passport))
        if re.fullmatch(r'\d{9,14}', tin):
            return JsonResponse(lookup.find('company', tin))
    except lookup.LookupFailed as error:
        return JsonResponse({'error': str(error), 'need_passport': error.need_passport}, status=error.status)
    return JsonResponse({'error': _("INN, JSHSHIR yoki pasport noto'g'ri kiritilgan.")}, status=400)


@login_required
def bank_by_mfo(request):
    return JsonResponse({'bank_address': lookup.bank_name(request.GET.get('mfo', '').strip())})


@login_required
def check_company(request):
    tin = request.GET.get("tin")
    yatt = request.GET.get("yatt") or request.GET.get("pinfl")
    if not tin and not yatt:
        return JsonResponse({'exists': False}, status=400)
    company = None
    if tin:
        company = Client_company.objects.filter(tin_number=tin).first()
    elif yatt:
        company = Client_company.objects.filter(pinfl_number_if_yatt=yatt).first()

    if company:
        return JsonResponse({
            'exists': True, 
            'type': _('Yuridik shaxs'), 
            'pinfl_number': company.pinfl_number_if_yatt, 
            'passport_series': company.passport_series_number_if_yatt,
            'tin_number': company.tin_number, 
            'name': company.client_name, 
            'address': company.address, 
            'account_number': company.account_number, 
            'mfo': company.mfo,
            'bank_address': company.bank_address, 
            'phone_number': company.phone_number, 
            'head_of_company': company.head_of_company, 
            'email': company.email,
            'verified': company.verified,
            'id': company.pk  # This should be returning the correct ID
        })
    else:
        return JsonResponse({'exists': False}, status=404)


@login_required
def check_person(request):
    pinfl = request.GET.get("pinfl")
    if not pinfl:
        return JsonResponse({'error': 'PINFL parameter is required'}, status=400)
    
    try:
        person = Client_Person.objects.get(pinfl=pinfl)
        return JsonResponse({
            'exists': True, 
            'type': _('Jismoniy shaxs'), 
            'name': person.client_name, 
            'address': person.address, 
            'pinfl_number': person.pinfl, 
            'tin_number': person.tin_number, 
            'passport_number': person.passport_number, 
            'phone_number': person.phone_number, 
            'email': person.email, 
            'head_of_company': person.head_of_company, 
            'verified': person.verified,
            'id': person.pk
        })
    except Client_Person.DoesNotExist:
        return JsonResponse({'exists': False}, status=404)



def site_email():
    """The address that sends for organisations without their own Gmail, or nothing while it has no password."""
    return settings.EMAIL_HOST_USER if settings.EMAIL_HOST_PASSWORD else ''


@login_required
def departments(request):

    profile = UserProfile.objects.select_related('user').get(user=request.user)
    department = profile.allowed_departments().annotate(
        contract_count=Count('contractnew', filter=Q(contractnew__deleted=False))).order_by('-id')

    return render(request, "users/department.html", {
        "profile": profile,
        "department": department,
        "site_email": site_email(),
        "can_create": profile.department_ids() is None,
    })

@login_required
def create_department(request):

    profile = get_object_or_404(UserProfile, user=request.user)
    if profile.department_ids() is not None:
        raise PermissionDenied
    return render(request, "users/add_department.html", {
        "profile": profile,
        "site_email": site_email(),
        "can_edit_mail": is_superadmin(request.user),
    }) 

@login_required
def save_department(request):
    if request.method == "POST":
        profile = get_object_or_404(UserProfile, user=request.user)
        department_id = request.POST.get("department_id")
        tin = request.POST.get("tin_number", "").strip() or None

        if department_id:
            department = get_object_or_404(profile.allowed_departments(), pk=department_id)
            created = False
        elif profile.department_ids() is not None:  # the panel limits this person to some organisations
            raise PermissionDenied
        else:
            department = Department.objects.filter(tin_number=tin).first() or Department()
            created = department.pk is None

        # ✅ Update fields
        department.tin_number = tin
        department.department_name = request.POST.get("department")
        department.address = request.POST.get("address")
        department.account_number = request.POST.get("account_number")
        department.bank_address = request.POST.get("bank_address")
        department.mfo = request.POST.get("mfo")
        department.phone_number = request.POST.get("phone_number")
        department.head_of_company = request.POST.get("head_of_company")
        department.category = request.POST.get("category")
        if is_superadmin(request.user):
            department.email = request.POST.get("email", "").strip() or None
            # The saved password is never sent to the browser. Empty means "keep it".
            app_password = request.POST.get("app_password", "").replace(" ", "")
            if not department.email:  # back to the site's mailbox
                department.app_password = None
            elif app_password:
                department.app_password = app_password
        if not save_checked(request, department, taken=_("Saqlanmadi: bu INN boshqa tashkilotga tegishli yoki maydonlardan biri to'ldirilmagan.")):
            return redirect(page_before(request, "users:departments"))

        if created:
            messages.success(request, _("Yangi tashkilot saqlandi."))
        else:
            messages.info(request, _("Tashkilot ma'lumotlari yangilandi."))
    return redirect("users:departments")

@login_required
def edit_department(request, pk):
    profile = UserProfile.objects.select_related('user').get(user=request.user)
    department = get_object_or_404(profile.allowed_departments(), pk=pk)

    return render(request, "users/add_department.html", {
        "profile": profile,
        "department": department,
        "site_email": site_email(),
        "can_edit_mail": is_superadmin(request.user),
    })
