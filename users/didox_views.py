"""The page where the top admin turns Didox on and off. The saved secrets are never sent to the browser."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _

from roadstar_project.language import translate_stored
from . import didox
from .models import DidoxSettings, UserProfile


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


@login_required
def settings_page(request):
    profile = UserProfile.objects.filter(user=request.user).first()
    if not (request.user.is_superuser or (profile and profile.role == 'superadmin')):
        raise PermissionDenied

    current = DidoxSettings.objects.filter(pk=DidoxSettings.PK).first() or DidoxSettings(pk=DidoxSettings.PK)
    form = DidoxForm(instance=current)
    if request.method == 'POST' and request.POST.get('action') == 'off':
        DidoxSettings.objects.filter(pk=current.pk).update(enabled=False, user_token='', last_error='')
        messages.success(request, _("Didox o'chirildi. Kalitlar saqlab qolindi."))
        return redirect('users:didox')
    if request.method == 'POST':
        form = DidoxForm(request.POST, instance=current)
        if form.is_valid():
            _turn_on(request, form)
            return redirect('users:didox')
        current = DidoxSettings.objects.filter(pk=current.pk).first() or DidoxSettings()
    return render(request, 'users/didox.html', {'form': form, 'didox': current, 'profile': profile})


def _turn_on(request, form):
    account = form.save(commit=False)
    account.enabled, account.user_token, account.last_error = True, '', ''
    account.save()
    try:
        didox.login(account)  # exactly one attempt
    except didox.DidoxError as error:
        messages.error(request, translate_stored(str(error)))
    else:
        messages.success(request, _("Didox yoqildi. Yangi mijozlarning bank rekvizitlari o'zi to'ladi."))
