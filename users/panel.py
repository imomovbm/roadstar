"""
The site's own admin panel, for superusers and the SuperAdmin role: staff, their
organisations, roles and passwords, and the numbers of the next contracts.
Nothing here deletes: a person who left is blocked, so contracts keep their author.
"""
from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _, pgettext
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from contracts.models import ContractNew
from contracts.services import last_used_number, upcoming_number
from .decorators import superadmin_required
from .forms import NumberForm, PasswordForm, StaffForm
from .listing import paginate
from .models import Department

SHOWN_NAME = Lower(Coalesce(NullIf('first_name', Value('')), 'username'))
STAFF_SEARCH = ['username', 'first_name', 'last_name', 'email', 'userprofile__phone']


# People who are not limited to some organisations, see UserProfile.department_ids().
EVERYWHERE = (Q(is_superuser=True) | Q(userprofile__role='superadmin')
              | Q(userprofile__isnull=False, userprofile__departments=None))


@superadmin_required
def users(request):
    people = User.objects.all()
    query = request.GET.get('q', '').strip()
    for word in query.split():
        people = people.filter(Q(*[(f'{field}__icontains', word) for field in STAFF_SEARCH], _connector=Q.OR))
    chosen = request.GET.get('department', '')
    department = Department.objects.filter(pk=chosen).first() if chosen.isdecimal() else None
    if department:
        people = people.filter(pk__in=User.objects.filter(EVERYWHERE | Q(userprofile__departments=department)).values('pk'))

    counts = people.aggregate(all=Count('pk'), active=Count('pk', filter=Q(is_active=True)))
    counts['blocked'] = counts['all'] - counts['active']
    status = request.GET.get('status')
    if status in ('active', 'blocked'):
        people = people.filter(is_active=status == 'active')
    else:
        status = 'all'
    people = people.select_related('userprofile').prefetch_related('userprofile__departments')
    return render(request, 'users/panel/users.html', {
        'page': paginate(request, people.order_by('-is_active', SHOWN_NAME), count=counts[status]),
        'query': query,
        'department': department,
        'departments': Department.objects.order_by('department_name'),
        'status': status,
        'tabs': [('all', _('Barchasi'), counts['all']), ('active', pgettext("ko'plik", 'Faol'), counts['active']),
                 ('blocked', pgettext("ko'plik", 'Bloklangan'), counts['blocked'])],
    })


def _person(request, pk):
    """The account, unless it is a superuser's and the one asking is not a superuser."""
    person = get_object_or_404(User.objects.select_related('userprofile'), pk=pk)
    if person.is_superuser and not request.user.is_superuser:
        raise PermissionDenied
    return person


def _show_login(request, person, password, created):
    """The only page that shows a password: right after it is set. Only its hash is saved."""
    return render(request, 'users/panel/login_ready.html', {'person': person, 'password': password, 'created': created})


@never_cache
@sensitive_post_parameters('password')
@superadmin_required
def create_user(request):
    chosen = request.GET.get('department', '')
    department = Department.objects.filter(pk=chosen).first() if chosen.isdecimal() else None
    form = StaffForm(request.POST or None, by=request.user, department=department)
    if request.method == 'POST' and form.is_valid():
        return _show_login(request, form.save(), form.cleaned_data['password'], created=True)
    return render(request, 'users/panel/user.html', {'form': form})


def _user_page(request, person, form=None, password_form=None):
    return render(request, 'users/panel/user.html', {
        'person': person,
        'form': form or StaffForm(instance=person, by=request.user),
        'password_form': password_form or PasswordForm(user=person),
        'contract_count': ContractNew.objects.filter(author=person, deleted=False).count(),
    })


@superadmin_required
def edit_user(request, pk):
    person = _person(request, pk)
    if request.method != 'POST':
        return _user_page(request, person)
    form = StaffForm(request.POST, instance=person, by=request.user)
    if not form.is_valid():
        # The form has already changed `person`; the page around it shows what is saved.
        return _user_page(request, _person(request, pk), form=form)
    form.save()
    messages.success(request, _("%(name)s: o'zgarishlar saqlandi.") % {'name': person.username})
    return redirect('panel:users')


@never_cache
@sensitive_post_parameters('password')
@superadmin_required
def set_password(request, pk):
    person = _person(request, pk)
    if request.method != 'POST' or person == request.user:  # one's own password: the profile page, which asks the old one
        return redirect('panel:edit_user', pk)
    form = PasswordForm(request.POST, user=person)
    if not form.is_valid():
        return _user_page(request, person, password_form=form)
    person.set_password(form.cleaned_data['password'])  # also signs the person out everywhere
    person.save()
    return _show_login(request, person, form.cleaned_data['password'], created=False)


@require_POST
@superadmin_required
def set_active(request, pk):
    person = _person(request, pk)
    if person == request.user:
        raise PermissionDenied
    person.is_active = request.POST.get('active') == '1'
    person.save()
    if person.is_active:
        messages.success(request, _("%(name)s yana saytga kira oladi.") % {'name': person.username})
    else:
        messages.success(request, _("%(name)s bloklandi va saytdan chiqarildi.") % {'name': person.username})
    return redirect('panel:edit_user', pk)


@superadmin_required
def companies(request):
    year = timezone.localdate().year
    departments = list(
        Department.objects.prefetch_related('limited_staff__user').order_by('department_name')
        .annotate(contract_count=Count('contractnew', filter=Q(
            contractnew__deleted=False, contractnew__created_date__year=year))))
    for department in departments:
        department.upcoming = upcoming_number(department, year)
        department.people = [profile.user for profile in department.limited_staff.all()
                             if profile.role != 'superadmin' and profile.user.is_active and not profile.user.is_superuser]
    everywhere = User.objects.filter(EVERYWHERE, is_active=True).distinct().count()
    return render(request, 'users/panel/companies.html', {
        'departments': departments, 'everywhere': everywhere, 'year': year})


@superadmin_required
def contract_number(request, pk):
    """Correct the number that the organisation's next contract gets. Existing contracts keep theirs."""
    year = timezone.localdate().year
    with transaction.atomic():
        department = get_object_or_404(Department.objects.select_for_update(no_key=True, of=('self',)), pk=pk)
        last, upcoming = last_used_number(department, year), upcoming_number(department, year)
        form = NumberForm(request.POST or None, last=last, initial={'number': upcoming})
        if request.method == 'POST' and form.is_valid():
            number = form.cleaned_data['number']
            department.next_number, department.next_number_year = number, year
            department.save()
            messages.success(request, _("%(name)s: keyingi shartnoma raqami %(number)s.") % {
                'name': department.department_name, 'number': number})
            return redirect('panel:companies')
    return render(request, 'users/panel/number.html', {
        'form': form, 'department': department, 'last': last, 'upcoming': upcoming, 'year': year})
