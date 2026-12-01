"""Test-only model (app label ``core_tests``, installed by test settings only)."""

from django.db import models

from core.base_models import ActivationMixin, BaseModel, CompanyOwned
from core.crypto import EncryptedJSONField, EncryptedTextField


class Widget(BaseModel, ActivationMixin, CompanyOwned):
    name = models.CharField(max_length=80)
    category = models.CharField(max_length=20, blank=True, default="")
    qty = models.IntegerField(null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_flagged = models.BooleanField(default=False)
    due_at = models.DateTimeField(null=True, blank=True)
    born_on = models.DateField(null=True, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL)
    notes = models.TextField(blank=True, default="")


class Secret(models.Model):
    """Holds encrypted columns for the crypto and key-rotation tests."""

    label = models.CharField(max_length=40, blank=True, default="")
    text = EncryptedTextField(null=True, blank=True)
    data = EncryptedJSONField(null=True, blank=True)
