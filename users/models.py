from django.contrib.auth.models import User
from django.db import models
from django.utils.translation import gettext_lazy as _

class Department(models.Model):
    department_name = models.CharField(max_length=100, blank=True, null=True)  # Only needed for regional/subadmins
    address = models.CharField(max_length=255, blank=True, null=True)
    tin_number = models.CharField(max_length=50, unique=True)
    account_number = models.CharField(max_length=50, blank=True, null=True)
    bank_address = models.CharField(max_length=255, blank=True, null=True)
    mfo = models.CharField(max_length=50, blank=True, null=True)
    phone_number = models.CharField(max_length=30, blank=True, null=True)
    email = models.EmailField(max_length=254, blank=True, null=True)  
    app_password = models.CharField(max_length=100, blank=True, null=True)
    head_of_company = models.CharField(max_length=100, blank=True, null=True)
    DEPARTMENT_CATEGORY = [
        ('1', _('Avtosalon')),
        ('2', _('Avtoehtiyot qismlari')),
    ]
    category = models.CharField(max_length=20, choices=DEPARTMENT_CATEGORY)
    # Set in the admin panel to correct the contract numbers. The next contract of that year takes the number
    # and empties both fields, see next_contract_code().
    next_number = models.PositiveIntegerField(blank=True, null=True)
    next_number_year = models.PositiveSmallIntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Tashkilot")
        verbose_name_plural = _("Tashkilotlar")

    def __str__(self):
        return f"{self.department_name}"

    @property
    def has_gmail(self):
        """Its clients get e-mails from its own Gmail. Without one they come from the site's mailbox."""
        return bool(self.email and self.app_password)


class Client_company(models.Model): 
    client_name = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    tin_number = models.CharField(max_length=50, unique=True, blank=True, null=True)
    pinfl_number_if_yatt = models.CharField(max_length=14, null=True, blank=True,)
    passport_series_number_if_yatt = models.CharField(max_length=10, null=True, blank=True)
    account_number = models.CharField(max_length=50, blank=True, null=True)
    bank_address = models.CharField(max_length=255, blank=True, null=True)
    mfo = models.CharField(max_length=50, blank=True, null=True)
    phone_number = models.CharField(max_length=30, blank=True, null=True)
    email = models.EmailField(max_length=254, blank=True, null=True)  
    head_of_company = models.CharField(max_length=100, blank=True, null=True)
    verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Yuridik shaxs yoki YATT")
        verbose_name_plural = _("Yuridik shaxs va YATT")

    def __str__(self):
        return f"{self.client_name}"

    @property
    def kind(self):
        """'company' or 'yatt' (a sole trader); a Client_Person is 'person'. The icons follow from it."""
        return 'yatt' if self.pinfl_number_if_yatt else 'company'

class Client_Person(models.Model): 
    kind = 'person'  # see Client_company.kind

    client_name = models.CharField(max_length=255, blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    tin_number = models.CharField(max_length=50, unique=True, blank=True, null=True)
    pinfl = models.CharField(max_length=50, unique=True)
    passport_number = models.CharField(max_length=255, blank=True, null=True)
    phone_number = models.CharField(max_length=30, blank=True, null=True)
    email = models.EmailField(max_length=254, blank=True, null=True)  
    head_of_company = models.CharField(max_length=100, blank=True, null=True)
    verified = models.BooleanField(default=False)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Jismoniy shaxs")
        verbose_name_plural = _("Jismoniy shaxslar")

    def __str__(self):
        return f"{self.client_name}"

class UserProfile(models.Model):
    ROLE_CHOICES = [
        ('superadmin', _('SuperAdmin')),
        ('regionaladmin', _('Filial')),
        ('moder', _('Moder')),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    department = models.ForeignKey(Department, on_delete=models.CASCADE, null=True, blank=True)  # the chosen one
    # The organisations this person may work in, set in the admin panel. Empty: all of them.
    departments = models.ManyToManyField(Department, blank=True, related_name='limited_staff')
    phone = models.CharField(max_length=30, blank=True, null=True)

    def department_ids(self):
        """The ids of the organisations this person may open, or None for all of them."""
        if self.role == 'superadmin' or self.user.is_superuser:
            return None
        return set(self.departments.values_list('pk', flat=True)) or None

    def allowed_departments(self):
        ids = self.department_ids()
        return Department.objects.all() if ids is None else Department.objects.filter(pk__in=ids)

    def __str__(self):
        return f"{self.user.username} : {self.role}"


class DidoxLogin(models.Model):
    """A Didox account and what users/didox.py remembers about it."""
    enabled = models.BooleanField(default=False)
    login = models.CharField(max_length=14, blank=True)
    password = models.CharField(max_length=255, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    user_token = models.TextField(blank=True)
    user_token_until = models.DateTimeField(null=True)
    retry_at = models.DateTimeField(null=True)  # no login before this time

    class Meta:
        abstract = True


class DidoxSettings(DidoxLogin):
    """One row: the partner token of the site and the main account. Without them the site never asks Didox anything."""
    PK = 1

    partner_token = models.TextField(blank=True)
    # The API-KEY that lets the pages of this site use the E-IMZO program of the signer. Bound to the domain, not a secret.
    eimzo_key = models.TextField(blank=True)
    banks = models.JSONField(default=dict)      # MFO: name
    banks_at = models.DateTimeField(null=True)

    company = ''  # signs in as itself, see DidoxAccount.company

    class Meta:
        verbose_name = verbose_name_plural = _("Didox sozlamalari")


class DidoxAccount(DidoxLogin):
    """The account that sends the contracts of one organisation. It uses the partner token of DidoxSettings."""
    department = models.OneToOneField(Department, on_delete=models.CASCADE, related_name='didox')

    partner_token = eimzo_key = ''  # not saved here: account_for() puts in those of DidoxSettings

    class Meta:
        verbose_name = _("Tashkilotning Didox hisobi")
        verbose_name_plural = _("Didox hisoblari")

    def __str__(self):
        return f"{self.department}"

    @property
    def company(self):
        """The INN to act for when a person signs in with their own JSHSHIR. '' when the organisation signs in itself."""
        return '' if self.login == self.department.tin_number else self.department.tin_number
