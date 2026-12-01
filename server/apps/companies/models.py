"""Company: the tenant (CONTRACTS section 2, plan "Data model"). Settings screens are U05."""

from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Upper

from core.base_models import ActivationMixin, BaseModel
from core.crypto import EncryptedTextField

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


class SmtpConfig(BaseModel):
    """One mail server per company: SMTP to send, IMAP to copy into the Sent folder.

    Passwords are Fernet-encrypted at rest and write-only through the API (``passwordSet`` only).
    ``last_test_*`` holds the outcome of the Test button; any change to a connection field clears
    it, so a config that was edited after its last test is not "tested".
    """

    SECURITY_STARTTLS = "starttls"
    SECURITY_SSL = "ssl"
    SECURITY_CHOICES = [(SECURITY_STARTTLS, "STARTTLS"), (SECURITY_SSL, "SSL/TLS")]

    company = models.OneToOneField(Company, on_delete=models.RESTRICT, related_name="smtp_config")
    smtp_host = models.CharField(max_length=253)
    smtp_port = models.PositiveIntegerField()
    smtp_security = models.CharField(max_length=10, choices=SECURITY_CHOICES)
    smtp_username = models.CharField(max_length=254, blank=True, default="")
    smtp_password = EncryptedTextField(null=True, blank=True)
    imap_host = models.CharField(max_length=253)
    imap_port = models.PositiveIntegerField()
    imap_security = models.CharField(max_length=10, choices=SECURITY_CHOICES)
    imap_sent_folder = models.CharField(max_length=100, default="Sent")
    imap_username = models.CharField(max_length=254, blank=True, default="")
    imap_password = EncryptedTextField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_detail = models.TextField(blank=True, default="")
    last_test_parts = models.JSONField(
        default=dict, blank=True
    )  # {"smtp": {ok, detail}, "imap": ...}

    def __str__(self) -> str:
        return f"SMTP settings of {self.company_id}"


class SenderAddress(BaseModel, ActivationMixin):
    """An approved mailbox a company may send from (plan: no free-text From anywhere).

    ``from_email`` must be on an allowed domain (checked on save and again at every send). The
    optional login is used when the mailbox login differs from the company's SMTP login. A sender
    can be the default only after a successful Test; one default per company (partial unique).
    """

    company = models.ForeignKey(Company, on_delete=models.RESTRICT, related_name="senders")
    from_name = models.CharField(max_length=200)
    from_email = models.EmailField(max_length=254)
    login_username = models.CharField(max_length=254, blank=True, default="")
    login_password = EncryptedTextField(null=True, blank=True)
    is_default = models.BooleanField(default=False)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_detail = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("from_email"), "company", name="sender_company_email_unique"
            ),
            models.UniqueConstraint(
                fields=["company"],
                condition=Q(is_default=True),
                name="sender_one_default_per_company",
            ),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(status="active"),
                name="sender_default_must_be_active",
            ),
        ]

    def __str__(self) -> str:
        return self.from_email
