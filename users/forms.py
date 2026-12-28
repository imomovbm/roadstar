"""The forms of the admin panel (panel.py)."""
from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from contracts import activity
from .models import Department, UserProfile

ROLE_TEXTS = {
    'superadmin': _("Hamma tashkilotlar va shu panel: foydalanuvchilar, email va Didox sozlamalari."),
    'regionaladmin': _("Shartnomalar, mijozlar, mahsulotlar va tashkilot rekvizitlari."),
    'moder': _("Hozircha huquqlari “Filial” bilan bir xil."),
}
# Django has no Uzbek texts for these.
PASSWORD_ERRORS = {
    'password_too_short': _("Parol kamida 8 ta belgidan iborat bo'lsin."),
    'password_too_common': _("Bu parol juda oddiy, uni topish oson."),
    'password_entirely_numeric': _("Parolda raqamdan tashqari harf ham bo'lsin."),
    'password_too_similar': _("Parol loginga yoki ismga juda o'xshash."),
}
REQUIRED = _("Bu maydonni to'ldiring.")


def _style(form):
    for field in form.fields.values():
        field.error_messages['required'] = REQUIRED
        if isinstance(field.widget, (forms.TextInput, forms.EmailInput, forms.PasswordInput)):
            field.widget.attrs['class'] = 'form-control'


def _check_password(password, user):
    try:
        validate_password(password, user)
    except forms.ValidationError as error:
        raise forms.ValidationError([PASSWORD_ERRORS.get(e.code, e) for e in error.error_list])


class PasswordForm(forms.Form):
    password = forms.CharField(
        label=_("Yangi parol"), max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        _style(self)

    def clean_password(self):
        _check_password(self.cleaned_data['password'], self.user)
        return self.cleaned_data['password']


def _department_names(profile):
    """What the activity log keeps about the organisations of a person."""
    names = profile.departments.order_by('department_name').values_list('department_name', flat=True)
    return ', '.join(name or '—' for name in names) or activity.EVERYWHERE


class StaffForm(forms.ModelForm):
    """A person with their role and the organisations they may work in."""
    ALL, SOME = 'all', 'some'

    phone = forms.CharField(label=_("Telefon"), max_length=30, required=False,
                            widget=forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel'}))
    role = forms.ChoiceField(label=_("Roli"), choices=UserProfile.ROLE_CHOICES)
    scope = forms.ChoiceField(choices=[(ALL, _("Barcha tashkilotlar")), (SOME, _("Faqat tanlanganlari"))])
    departments = forms.ModelMultipleChoiceField(queryset=Department.objects.order_by('department_name'), required=False)

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email']
        labels = {'username': _("Login"), 'first_name': _("Ism"), 'last_name': _("Familiya"), 'email': "Email"}
        help_texts = {'username': _("Harflar, raqamlar va @ . + - _ belgilari.")}
        error_messages = {'username': {
            'unique': _("Bu login band. Boshqasini tanlang."),
            'invalid': _("Faqat harflar, raqamlar va @ . + - _ belgilari mumkin."),
        }, 'email': {'invalid': _("Email noto'g'ri. Masalan: ism@mail.uz")}}
        widgets = {'username': forms.TextInput(attrs={'autocapitalize': 'none', 'spellcheck': 'false', 'autocomplete': 'off'})}

    def __init__(self, *args, by, department=None, **kwargs):
        """`by` is the administrator at the screen, `department` the organisation chosen beforehand for a new person."""
        super().__init__(*args, **kwargs)
        user = self.instance
        self.profile = UserProfile.objects.filter(user=user).first() if user.pk else None
        profile = self.profile or UserProfile(role='superadmin' if user.is_superuser else 'moder')
        chosen = list(profile.departments.values_list('pk', flat=True)) if self.profile else [department.pk] if department else []
        self.initial.update(phone=profile.phone, role=profile.role, departments=chosen, scope=self.SOME if chosen else self.ALL)
        # A superuser can open everything whatever the role says, and nobody takes the panel away from themselves.
        self.fixed_role = user.is_superuser or user == by
        if self.fixed_role:
            for name in ('role', 'scope', 'departments'):
                del self.fields[name]
        if not user.pk:
            self.fields['password'] = forms.CharField(
                label=_("Parol"), max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
        _style(self)

    def roles(self):
        """(value, name, what it allows) for the cards of the page."""
        return [(value, name, ROLE_TEXTS[value]) for value, name in UserProfile.ROLE_CHOICES]

    def shown_departments(self):
        """(department, is it ticked)"""
        ticked = {str(value) for value in self['departments'].value() or []}
        return [(department, str(department.pk) in ticked) for department in self.fields['departments'].queryset]

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Bu login band. Boshqasini tanlang."))
        return username

    def clean(self):
        data = super().clean()
        if data.get('role') == 'superadmin' or data.get('scope') == self.ALL:
            data['departments'] = []
        elif 'departments' in self.fields and not data.get('departments') and 'departments' not in self.errors:
            self.add_error('departments', _("Kamida bitta tashkilotni tanlang."))
        return data

    def _post_clean(self):
        super()._post_clean()  # fills the user in, so that the password can be compared with the name
        if self.cleaned_data.get('password'):
            try:
                _check_password(self.cleaned_data['password'], self.instance)
            except forms.ValidationError as error:
                self.add_error('password', error)

    @transaction.atomic
    def save(self):
        user = super().save(commit=False)
        if self.cleaned_data.get('password'):
            user.set_password(self.cleaned_data['password'])
        user.save()
        profile = self.profile or UserProfile(user=user, role='superadmin' if user.is_superuser else 'moder')
        profile.user = user
        profile.phone = self.cleaned_data['phone']
        if self.fixed_role:
            profile.save()
            return user
        chosen = list(self.cleaned_data['departments'])
        profile.role = self.cleaned_data['role']
        if chosen and profile.department not in chosen:
            # With one organisation there is nothing to choose; otherwise the site asks at the next click.
            profile.department = chosen[0] if len(chosen) == 1 else None
        profile.save()
        before = _department_names(profile)
        profile.departments.set(chosen)
        after = _department_names(profile)
        if before != after:
            activity.record(user, changes=[['departments', before, after]])
        return user


class NumberForm(forms.Form):
    """The number of an organisation's next contract."""
    number = forms.IntegerField(
        label=_("Keyingi shartnoma raqami"), min_value=1, max_value=999_999,
        error_messages={'required': REQUIRED, 'invalid': _("Butun son yozing."),
                        'min_value': _("Butun son yozing."), 'max_value': _("Raqam juda katta.")},
        widget=forms.TextInput(attrs={'class': 'form-control', 'inputmode': 'numeric', 'data-mask': 'digits', 'autocomplete': 'off'}))

    def __init__(self, *args, last, **kwargs):
        super().__init__(*args, **kwargs)
        self.last = last

    def clean_number(self):
        number = self.cleaned_data['number']
        if number <= self.last:
            raise forms.ValidationError(
                _("Shu yil %(last)s-shartnoma bor. Undan katta raqam yozing."), params={'last': self.last})
        return number
