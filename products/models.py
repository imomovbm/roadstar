from django.db import models
from django.utils.translation import gettext_lazy as _


# Create your models here.
class Mahsulot(models.Model):  
    item_name = models.CharField(max_length=255, blank=True, null=True)
    code = models.CharField(max_length=255, blank=True, null=True)
    cypher_code = models.CharField(max_length=255, blank=True, null=True)
    measurement = models.CharField(max_length=255, blank=True, null=True)
    category = models.CharField(max_length=25, blank=True, null=True)
    default_cost = models.BigIntegerField(blank=True, null=True)
    # A slug from products/kinds.py. Empty: the picture is guessed from the name.
    picture = models.CharField(max_length=20, blank=True, default='')
    deleted = models.BooleanField(default=False)  
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Mahsulot")
        verbose_name_plural = _("Mahsulotlar")

    def __str__(self):
        return f"{self.item_name}"