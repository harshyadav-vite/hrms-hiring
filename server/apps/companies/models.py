"""Company: the tenant (CONTRACTS section 2, plan "Data model"). Settings screens are U05."""

from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Upper

from core.base_models import ActivationMixin, BaseModel

DEFAULT_DECLARATION_TEXT = (
    "I declare that the information I have given in this application is true and complete "
    "to the best of my knowledge."
)  # AS-05


def default_brand_tokens() -> dict:
    """AS-17: navy and orange, Cormorant Garamond headings, Inter body."""
    return {
        "primary": "#1B2A4A",
        "accent": "#E8692E",
        "headingFont": "Cormorant Garamond",
        "bodyFont": "Inter",
    }


class Company(BaseModel, ActivationMixin):
    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=300, blank=True, default="")
    slug = models.SlugField(max_length=50, unique=True)
    code = models.CharField(max_length=16, unique=True)  # upper-case, used in numbers (AS-28)
    address = models.TextField(blank=True, default="")
    logo = models.ForeignKey(
        "core.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    brand_tokens = models.JSONField(default=default_brand_tokens, blank=True)
    allowed_email_domains = ArrayField(
        models.CharField(max_length=255), default=list, blank=True
    )  # sender / CC domains (J04, J06)
    allowed_origins = ArrayField(models.CharField(max_length=255), default=list, blank=True)  # C09
    setup_complete = models.BooleanField(default=False)
    declaration_text = models.TextField(default=DEFAULT_DECLARATION_TEXT)

    class Meta:
        verbose_name_plural = "companies"
        constraints = [
            models.CheckConstraint(condition=Q(code=Upper("code")), name="company_code_uppercase"),
        ]

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.slug = (self.slug or "").strip().lower()
        self.allowed_email_domains = sorted(
            {d.strip().lower() for d in self.allowed_email_domains or [] if d.strip()}
        )
        self.allowed_origins = [
            o.strip().rstrip("/") for o in self.allowed_origins or [] if o.strip()
        ]
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name
