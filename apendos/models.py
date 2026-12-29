"""What the site writes down for /apendos/ by itself, see recording.py."""
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class SiteError(models.Model):
    """An error page, or another failure in the code. The same failure again only raises `count`."""
    key = models.CharField(max_length=32, unique=True, editable=False)
    title = models.CharField(max_length=255)
    place = models.CharField(max_length=255, blank=True)    # the line of our own code
    address = models.CharField(max_length=255, blank=True)  # the page, without what follows "?"
    person = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    details = models.TextField(blank=True)
    count = models.PositiveIntegerField(default=1)
    first_at = models.DateTimeField(default=timezone.now)
    last_at = models.DateTimeField(default=timezone.now)
    solved_at = models.DateTimeField(null=True, blank=True)  # empty again when it comes back

    class Meta:
        verbose_name = _("Sayt xatosi")
        verbose_name_plural = _("Sayt xatolari")

    def __str__(self):
        return self.title


class FailedSignIn(models.Model):
    """A refused password. The same login from the same address within an hour is one row."""
    login = models.CharField(max_length=150)  # the beginning only, when there is no such account: it can be a password
    person = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    ip = models.GenericIPAddressField(null=True, blank=True)
    browser = models.CharField(max_length=255, blank=True)
    count = models.PositiveIntegerField(default=1)
    first_at = models.DateTimeField(default=timezone.now)
    last_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("Rad etilgan kirish")
        verbose_name_plural = _("Rad etilgan kirishlar")

    def __str__(self):
        return self.login
