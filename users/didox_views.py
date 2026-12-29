"""
Where the top admin turns Didox on and off: the main account with the partner token, the site key of E-IMZO, and the
accounts that send the contracts of the organisations. The saved secrets are never sent to the browser.
"""
import re

from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _

from roadstar_project.language import translate_stored
from . import didox
from .decorators import superadmin_required
from .models import Department, DidoxAccount, DidoxSettings


class DidoxForm(forms.ModelForm):
    class Meta:
        model = DidoxSettings
        fields = ['partner_token', 'login', 'password']
        labels = {'partner_token': _("Hamkor tokeni"), 'login': _("Didox hisobining INN yoki JSHSHIR raqami"),
                  'password': _("Didox paroli")}
        widgets = {
            'partner_token': forms.PasswordInput(attrs={'autocomplete': 'off'}),
            'login': forms.TextInput(attrs={'autocomplete': 'off', 'inputmode': 'numeric'}),
            'password': forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.saved = {name: getattr(self.instance, name) for name in self.fields}
        for name, field in self.fields.items():
            field.widget.attrs['class'] = 'form-control'
            if name != 'login' and self.saved[name]:
                field.widget.attrs['placeholder'] = _("Saqlangan")
                field.help_text = _("Bo'sh qoldirsangiz, saqlangani o'zgarmaydi.")

    def clean(self):
        data = super().clean()
        for name in self.fields:
            data[name] = data.get(name) or (self.saved[name] if name != 'login' else '')
            if not data[name] and name not in self.errors:
                self.add_error(name, _("Bu maydonni to'ldiring."))
        return data

    def clean_login(self):
        login = self.cleaned_data['login']
        if login and not (login.isascii() and login.isdigit() and len(login) in (9, 14)):
            raise forms.ValidationError(_("INN 9 ta, JSHSHIR 14 ta raqam bo'lishi kerak."))
        return login


class DidoxAccountForm(DidoxForm):
    class Meta(DidoxForm.Meta):
        model = DidoxAccount
        fields = ['login', 'password']

    def clean_login(self):
        login = super().clean_login()
        if len(login) == 9 and login != self.instance.department.tin_number:
            raise forms.ValidationError(_("Bu boshqa tashkilotning INN raqami. Tashkilotning o'z INN raqamini yoki xodimning JSHSHIR raqamini yozing."))
        return login


class EimzoForm(forms.ModelForm):
    """The site key. Everyone who signs gets it in the page, so it is shown here too."""
    class Meta:
        model = DidoxSettings
        fields = ['eimzo_key']
        labels = {'eimzo_key': _("Sayt kaliti (API-KEY)")}
        widgets = {'eimzo_key': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off', 'spellcheck': 'false'})}

    def clean_eimzo_key(self):
        key = self.cleaned_data['eimzo_key']
        if key and not re.fullmatch(r'[0-9A-Za-z+/=_-]{32,1000}', key):
            raise forms.ValidationError(_("Bu sayt kalitiga o'xshamaydi. Uni probelsiz va qo'shtirnoqsiz, to'liq nusxalang."))
        return key


@superadmin_required
def settings_page(request):
    current = DidoxSettings.objects.filter(pk=DidoxSettings.PK).first() or DidoxSettings(pk=DidoxSettings.PK)
    form = DidoxForm(instance=current)
    if request.method == 'POST' and request.POST.get('action') == 'off':
        if current.enabled:
            current.enabled, current.user_token, current.last_error = False, '', ''
            current.save(update_fields=['enabled', 'user_token', 'last_error'])
        messages.success(request, _("Didox o'chirildi. Kalitlar saqlab qolindi."))
        return redirect('users:didox')
    if request.method == 'POST' and request.POST.get('action') == 'eimzo':
        return _save_site_key(request, current)
    if request.method == 'POST':
        form = DidoxForm(request.POST, instance=current)
        if form.is_valid():
            _turn_on(request, form, _("Didox yoqildi. Yangi mijozlarning bank rekvizitlari o'zi to'ladi."))
            return redirect('users:didox')
        current = DidoxSettings.objects.filter(pk=current.pk).first() or DidoxSettings()
    return _settings(request, form, current, EimzoForm(instance=current))


def _settings(request, form, current, eimzo):
    return render(request, 'users/didox.html', {
        'form': form, 'didox': current, 'eimzo': eimzo, 'senders': _senders(current) if current.enabled else None})


def _save_site_key(request, current):
    """A form of its own: saving the other one signs in to Didox, which counts wrong passwords."""
    if not current.enabled:
        return redirect('users:didox')
    eimzo = EimzoForm(request.POST, instance=current)
    if not eimzo.is_valid():
        current = DidoxSettings.objects.get(pk=current.pk)
        return _settings(request, DidoxForm(instance=current), current, eimzo)
    current.save(update_fields=['eimzo_key'])
    messages.success(request, _("Endi shartnomalarni saytning o'zida imzolash mumkin.") if current.eimzo_key else _(
        "Saytda imzolash o'chirildi. Shartnomalar didox.uz da imzolanadi."))
    return redirect('users:didox')


def _senders(main):
    """The organisations, each with the Didox account that sends its contracts."""
    departments = list(Department.objects.select_related('didox').order_by('department_name', 'pk'))
    for department in departments:
        department.own_didox = getattr(department, 'didox', None)
        department.uses_main = main.login == department.tin_number and not (department.own_didox and department.own_didox.enabled)
    return departments


@superadmin_required
def account_page(request, pk):
    """The Didox account of one organisation."""
    department = get_object_or_404(Department, pk=pk)
    main = didox.account()
    if main is None:
        messages.warning(request, _("Avval hamkor tokenini kiritib, Didoxni yoqing."))
        return redirect('users:didox')

    def saved():
        return DidoxAccount.objects.filter(department=department).first() or DidoxAccount(
            department=department, login=department.tin_number)

    current = saved()
    form = DidoxAccountForm(instance=current)
    if request.method == 'POST' and request.POST.get('action') == 'off':
        if current.enabled:
            current.enabled, current.user_token, current.last_error = False, '', ''
            current.save(update_fields=['enabled', 'user_token', 'last_error'])
        messages.success(request, _("%(name)s shartnomalari endi Didoxga yuborilmaydi.") % {'name': department})
        return redirect('users:didox')
    if request.method == 'POST':
        form = DidoxAccountForm(request.POST, instance=current)
        if form.is_valid():
            form.instance.partner_token = main.partner_token
            if _turn_on(request, form, _("%(name)s shartnomalarini endi Didoxga yuborish mumkin.") % {'name': department}):
                return redirect('users:didox')
            return redirect('users:didox_account', pk=pk)
        current = saved()
    return render(request, 'users/didox_account.html', {'form': form, 'didox': current, 'department': department})


def _turn_on(request, form, done):
    """Save, and sign in once. True when Didox accepted it."""
    account = form.save(commit=False)
    account.enabled, account.user_token, account.last_error = True, '', ''
    account.save()
    try:
        didox.login(account)  # exactly one attempt
    except didox.DidoxError as error:
        messages.error(request, translate_stored(str(error)))
        return False
    messages.success(request, done)
    return True
