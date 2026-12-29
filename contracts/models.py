from django.contrib.auth.models import User
from django.db import models
from django.db.models.functions import Coalesce
from users.models import Client_company, Client_Person, Department
from products.models import Mahsulot
import uuid
from datetime import timedelta
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey
    
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def default_paragraph_numbers():
    return [2, 3, 4, 5]
    
class ContractNew(models.Model):
    code = models.CharField(max_length=20, blank=True, null=True)
    summ = models.BigIntegerField(blank=True, null=True)
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    partner =  models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True)
    manager = models.CharField(max_length=50, blank=True, null=True)
    # Numbers start from 1 every year, so create_contract() takes the date and the number from one moment.
    created_date = models.DateField(default=timezone.localdate, editable=False)
    is_public = models.BooleanField(default=False)
    public_token = models.CharField(max_length=36, unique=True, blank=True, null=True)
    done_deal = models.BooleanField(default=False)
    canceled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    deleted = models.BooleanField(default=False)
    paragraph_numbers = models.JSONField(default=default_paragraph_numbers, blank=True)
    # Copied from the organisation's template when the contract is made, then changed by the points editor. None: a contract
    # from before the templates, whose text nobody edited, see sections.py.
    sections = models.JSONField(null=True, blank=True, editable=False)
    # The same for the columns of the product table, see columns.py. None: the table as it always was.
    columns = models.JSONField(null=True, blank=True, editable=False)
    # And for the last section, with the details of the two sides, see parties.py. None: as it always was.
    parties = models.JSONField(null=True, blank=True, editable=False)
    # A contract from before both sides had one pair of names. Its introduction and section 1 keep the words that were signed.
    old_party_names = models.BooleanField(default=False, editable=False)
    
    # Optional foreign keys to either one of the client types
    client_company = models.ForeignKey(
        Client_company, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='contracts_as_company'
    )
    client_person = models.ForeignKey(
        Client_Person, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='contracts_as_person'
    )

    # The additional agreement whose product table is in force. None: the contract's own table is. Set by agreements.py.
    goods_agreement = models.ForeignKey('Agreement', on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name='+')
    # What lists and totals count: the sum after additional agreements. `summ` stays the sum of the signed contract.
    # To count the signed sum again, use F('summ') here and return self.summ from current_summ.
    CURRENT_SUMM = Coalesce('goods_agreement__summ', 'summ')

    # One contract is in exactly one of these states. The lists, the counters
    # and the badge all use them, so the numbers always agree.
    CANCELED, CLOSED, OPEN = 'canceled', 'closed', 'open'
    STATUS_FILTERS = {
        OPEN: models.Q(done_deal=False, canceled=False),
        CLOSED: models.Q(done_deal=True, canceled=False),
        CANCELED: models.Q(canceled=True),
    }
    STATUS_LABELS = {OPEN: _('Ochiq'), CLOSED: _('Yopilgan'), CANCELED: _('Bekor qilingan')}

    class Meta:
        verbose_name = _("Shartnoma")
        verbose_name_plural = _("Shartnomalar")

    def __str__(self):
        return f"№ {self.code}"

    @classmethod
    def status_of(cls, done_deal, canceled):
        if canceled:
            return cls.CANCELED
        return cls.CLOSED if done_deal else cls.OPEN

    @property
    def status(self):
        return self.status_of(self.done_deal, self.canceled)

    @property
    def current_summ(self):
        """The sum in force. Lists that show it need select_related('goods_agreement')."""
        return self.goods_agreement.summ if self.goods_agreement else self.summ

    @property
    def status_label(self):
        return self.STATUS_LABELS[self.status]

    def save(self, *args, **kwargs):
        if self.is_public and not self.public_token:
            self.public_token = str(uuid.uuid4())
        super().save(*args, **kwargs)

    def make_public(self):
        """The QR code and the client's link. Leaves updated_at alone: it is the date of a cancellation."""
        self.is_public = True
        self.save(update_fields=['is_public', 'public_token'])

    def get_client(self):
        return self.client_company or self.client_person
    
    def client_type(self):
        if self.client_company:
            return "company"
        elif self.client_person:
            return "person"
            
    def get_client_name(self):
        if self.client_company:
            return self.client_company.client_name
        elif self.client_person:
            return self.client_person.client_name
        return None
    
    def get_phone_number(self):
        if self.client_company:
            return self.client_company.phone_number
        elif self.client_person:
            return self.client_person.phone_number
        return None
    
    def get_tin_number(self):
        if self.client_company:
            return self.client_company.tin_number or ''
        elif self.client_person:
            return self.client_person.tin_number or ''
        return None
    
    def get_head_of_company(self):
        if self.client_company:
            return self.client_company.head_of_company
        elif self.client_person:
            return self.client_person.head_of_company
        return None


class ContractContext(models.Model):
    KEY_CHOICES = [
    ('header', 'header'),
    ('text', 'text'),
    ]
    contract = models.ForeignKey(ContractNew, on_delete=models.CASCADE, related_name="contexts")
    paragraph_number = models.IntegerField(blank=True, null=True)
    key = models.CharField(max_length=10, blank=True, null=True, choices=KEY_CHOICES)
    value = models.IntegerField(blank=True, null=True)
    paragraph_text = models.TextField(blank=True, null=True)
    deleted = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.contract.pk} - Paragraflar {self.paragraph_number}"

class ContractTemplate(models.Model):
    """The text that new contracts of an organisation start with. No row yet: the standard text of the site (sections.py)."""
    department = models.OneToOneField(Department, on_delete=models.CASCADE, related_name='contract_template')
    sections = models.JSONField()
    columns = models.JSONField(null=True, blank=True)
    parties = models.JSONField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Shartnoma shabloni")
        verbose_name_plural = _("Shartnoma shablonlari")

    def __str__(self):
        return f"{self.department} shabloni"


class SavedClause(models.Model):
    """A text that staff keep, to insert it into other contracts."""
    text = models.TextField()
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Tayyor band")
        verbose_name_plural = _("Tayyor bandlar")

    def __str__(self):
        return f"{self._meta.verbose_name} {self.pk}"


class Agreement(models.Model):
    contract = models.ForeignKey(ContractNew, on_delete=models.CASCADE, related_name="agreement")
    code = models.IntegerField(blank=True, null=True)
    created_date = models.DateField(auto_now_add=True)
    is_public = models.BooleanField(default=False)
    deleted = models.BooleanField(default=False)
    # Only when it changes the product table (AgreementItem): the new sum of the contract.
    summ = models.BigIntegerField(blank=True, null=True)

    class Meta:
        verbose_name = _("Qo'shimcha kelishuv")
        verbose_name_plural = _("Qo'shimcha kelishuvlar")

    @property
    def changes_goods(self):
        return self.summ is not None

    def __str__(self):
        return f"{self.pk}"

class AgreementContext(models.Model):
    agreement_num = models.ForeignKey(Agreement, on_delete=models.CASCADE, related_name="agreement_contexts")
    paragraph_number = models.CharField(max_length=5,blank=True, null=True)
    paragraph_text = models.TextField(blank=True, null=True)
    deleted = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.agreement_num} - Paragraflar {self.paragraph_number}:{self.paragraph_text}"


class ProductLine(models.Model):
    """One product with its price and quantity. goods.py turns such rows into the table of a document."""
    item = models.ForeignKey(Mahsulot, on_delete=models.CASCADE)
    cost = models.BigIntegerField(blank=True, null=True)
    amount = models.IntegerField(blank=True, null=True)
    # "Izoh": printed after the product's name, only in this document
    note = models.CharField(max_length=300, blank=True, default='')
    deleted = models.BooleanField(default=False)

    class Meta:
        abstract = True


class ContractItem(ProductLine):
    contract = models.ForeignKey(ContractNew, on_delete=models.CASCADE, related_name="contract_items")

    def __str__(self):
        return f"{self.item.item_name} in {self.contract.pk}"


class AgreementItem(ProductLine):
    """A row of the product table that an additional agreement puts in the place of the contract's one."""
    agreement = models.ForeignKey(Agreement, on_delete=models.CASCADE, related_name="items")

    def __str__(self):
        return f"{self.item.item_name} in agreement {self.agreement_id}"


class ActivityLog(models.Model):
    """Who did what, and when. Written by activity.py, shown to a SuperAdmin on users/activity."""
    EVENT_CHOICES = [
        ('create', _('yaratildi')),
        ('edit', _('o\'zgartirildi')),
        ('delete', _('o\'chirildi')),
        ('close', _('yopildi')),
        ('cancel', _('bekor qilindi')),
        ('archive', _('arxivga olindi')),
        ('restore', _('qaytarildi')),
        ('resend', _('xabar qayta yuborildi')),
        ('login', _('saytga kirdi')),
    ]

    # None: nobody was signed in, for example a command on the server.
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    author_name = models.CharField(max_length=150, blank=True)  # stays when the account is deleted
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True)
    event = models.CharField(max_length=10, choices=EVENT_CHOICES)
    # For "what object was changed":
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    label = models.CharField(max_length=255, blank=True)  # its name at that time
    changes = models.JSONField(default=list, blank=True)  # [[field, old, new], ...]
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Harakat")
        verbose_name_plural = _("Harakatlar tarixi")
        indexes = [models.Index(fields=['content_type', 'object_id'], name='activity_object_idx')]

    def __str__(self):
        return f"{self.label} {self.event} by {self.author_name}"


class Notification(models.Model):
    """An e-mail or SMS waiting to be sent, or already sent. See notifications.py."""
    EMAIL = 'email'
    SMS = 'sms'
    CHANNEL_CHOICES = [(EMAIL, 'Email'), (SMS, 'SMS')]

    PENDING = 'pending'
    SENDING = 'sending'
    SENT = 'sent'
    FAILED = 'failed'
    STATUS_CHOICES = [
        (PENDING, _('navbatda')),
        (SENDING, _('yuborilmoqda')),
        (SENT, _('yuborildi')),
        (FAILED, _('yuborilmadi')),
    ]

    contract = models.ForeignKey(ContractNew, on_delete=models.CASCADE, related_name="notifications")
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES)
    recipient = models.CharField(max_length=254)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField()
    attach_pdf = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    locked_at = models.DateTimeField(blank=True, null=True)
    last_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(blank=True, null=True)
    # A failed message rings the bell of its organisation until one of the staff marks it as read.
    read_at = models.DateTimeField(blank=True, null=True)
    read_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    UNREAD = models.Q(status=FAILED, read_at=None, contract__deleted=False)

    @property
    def can_resend(self):
        """Not sent, and not going to be sent in the next seconds anyway."""
        if self.status == self.PENDING:
            return bool(self.last_error) or self.next_attempt_at < timezone.now() - timedelta(minutes=1)
        return self.status == self.FAILED

    @property
    def in_progress(self):
        return self.status in (self.PENDING, self.SENDING) and not self.can_resend

    @property
    def retry_at(self):
        """When the site tries again by itself."""
        if self.status == self.PENDING and self.last_error and self.next_attempt_at > timezone.now():
            return self.next_attempt_at

    class Meta:
        verbose_name = _("Xabar")
        verbose_name_plural = _("Xabarlar")
        indexes = [
            models.Index(fields=['status', 'next_attempt_at'], name='notification_due_idx'),
            models.Index(fields=['-id'], condition=models.Q(status='failed', read_at=None), name='notification_unread_idx'),
        ]

    def __str__(self):
        return f"{self.get_channel_display()} {self.recipient}: {self.get_status_display()}"


class DidoxDocument(models.Model):
    """The contract as a document in Didox. One row: sending it again replaces the earlier document. See didox_documents.py."""
    DRAFT, WAITING, OURS, SIGNED, REJECTED, CANCELED, GONE, OTHER = (
        'draft', 'waiting', 'ours', 'signed', 'rejected', 'canceled', 'gone', 'other')
    STATUS_CHOICES = [
        (DRAFT, _('imzolanmagan qoralama')),
        (WAITING, _('mijoz imzosi kutilmoqda')),
        (OURS, _('sizning imzongiz kutilmoqda')),
        (SIGNED, _('ikki tomon imzoladi')),
        (REJECTED, _('mijoz rad etdi')),
        (CANCELED, _('Didoxda bekor qilindi')),
        (GONE, _("qoralama o'chirildi")),
        (OTHER, _("holatini didox.uz da ko'ring")),
    ]
    # Didox's own numbers: https://api-docs.didox.uz/ru/integrators-catalogs
    CODES = {0: DRAFT, 1: WAITING, 2: OURS, 3: SIGNED, 4: REJECTED, 5: CANCELED, 55: GONE}
    WITH_CLIENT = (WAITING, OURS, SIGNED)  # the text cannot change any more
    FINAL = (REJECTED, CANCELED, GONE)     # it can be sent again

    contract = models.OneToOneField(ContractNew, on_delete=models.CASCADE, related_name='didox')
    doc_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, blank=True)  # '': Didox has never had it
    comment = models.TextField(blank=True)  # why the client rejected it
    fingerprint = models.CharField(max_length=64, blank=True)  # of what was sent, to see later changes
    sent_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    sent_at = models.DateTimeField(null=True)     # when the draft was made
    changed_at = models.DateTimeField(null=True)  # when the site saw the present status first
    checked_at = models.DateTimeField(null=True)  # when Didox last answered about it
    tried_at = models.DateTimeField(null=True)    # when it was last asked in the background
    busy_until = models.DateTimeField(null=True)  # somebody is sending it at this moment
    last_error = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = _("Didoxdagi hujjat")
        verbose_name_plural = _("Didoxdagi hujjatlar")

    def __str__(self):
        return f"Didox: {self.contract}"
