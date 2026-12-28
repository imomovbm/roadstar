from django import forms
from django.contrib.auth.models import User
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from .models import Department, UserProfile

class CustomUserForm(forms.ModelForm):
    role = forms.ChoiceField(label=_("Roli"), choices=UserProfile.ROLE_CHOICES, initial='moder')
    department = forms.ModelChoiceField(
        label=_("Tashkilot"), queryset=Department.objects.order_by('department_name'), required=False,
        empty_label=_("Kirganda o'zi tanlaydi"))

    class Meta:
        model = User
        fields = ['username', 'email', 'password']
        labels = {'username': _("Login"), 'email': "Email", 'password': _("Parol")}
        help_texts = {'username': _("Lotin harflari, raqamlar va @ . + - _ belgilari.")}
        error_messages = {
            'username': {
                'unique': _("Bu login band. Boshqasini tanlang."),
                'invalid': _("Faqat lotin harflari, raqamlar va @ . + - _ belgilari mumkin."),
            },
        }
        widgets = {'password': forms.PasswordInput(attrs={'autocomplete': 'new-password'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.error_messages['required'] = _("Bu maydonni to'ldiring.")
            select = isinstance(field.widget, forms.Select)
            field.widget.attrs['class'] = 'form-select' if select else 'form-control'

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])  # Hash password
        if commit:
            user.save()
            UserProfile.objects.create(
                user=user,
                role=self.cleaned_data['role'],
                department=self.cleaned_data['department']
            )
        return user
