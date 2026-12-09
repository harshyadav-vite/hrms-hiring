"""Users, sessions and company memberships (CONTRACTS section 4.7). Flows live in U04."""

from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.base_models import ActivationMixin, BaseModel
from core.crypto import EncryptedTextField
from core.errors import ValidationFailed
from core.ids import uuid7
from core.permissions.roles import ROLES


class UserManager(BaseUserManager):
    use_in_migrations = False

    def _make(self, email: str, password: str | None, **extra):
        if not email:
            raise ValueError("An email address is required")
        user = self.model(email=email, **extra)  # save() lower-cases the email
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_technical_admin", False)
        return self._make(email, password, **extra)

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra["is_technical_admin"] = True
        return self._make(email, password, **extra)

    def get_by_natural_key(self, username):
        return self.get(email=(username or "").strip().lower())


class User(AbstractBaseUser, PermissionsMixin, BaseModel, ActivationMixin):
    email = models.EmailField(max_length=254, unique=True)
    full_name = models.CharField(max_length=200)
    employee_id = models.CharField(max_length=40, unique=True)  # entered manually (E10)
    is_technical_admin = models.BooleanField(default=False)
    auth_version = models.PositiveIntegerField(default=1)  # bump to revoke every access token
    must_change_password = models.BooleanField(default=False)
    last_login_at = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    # Set when an administrator reactivates the account, so the 90-day dormancy rule (C05) counts
    # from then and not from the old last login.
    reactivated_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name", "employee_id"]

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(email=Lower("email")), name="user_email_lowercase"),
            models.CheckConstraint(
                condition=~Q(employee_id=""), name="user_employee_id_not_blank"
            ),  # E10: required
        ]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        self.full_name = (self.full_name or "").strip()
        self.employee_id = (self.employee_id or "").strip()
        super().save(*args, **kwargs)

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.status == self.STATUS_ACTIVE

    @property
    def is_staff(self) -> bool:
        return False  # Django admin is not installed (C15)

    def __str__(self) -> str:
        return self.email


class AuthSession(models.Model):
    """One login session = one refresh-token family. ``id`` is the family id."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_sessions")
    login_at = models.DateTimeField()
    absolute_expires_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    refresh_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    rotated_hashes = models.JSONField(default=list, blank=True)
    # When the newest rotation happened, and whether the one-time grace re-issue was spent for it.
    rotated_at = models.DateTimeField(null=True, blank=True)
    grace_used_at = models.DateTimeField(null=True, blank=True)
    # The newest refresh token, encrypted, kept only so the one-time grace re-issue can hand the
    # same cookie to a duplicate request. Cleared on that use, on the next rotation, on revocation.
    grace_successor = EncryptedTextField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=60, blank=True, default="")
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")
    device_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["user", "revoked_at"], name="authsession_user_revoked")]


def validate_roles(roles) -> None:
    unknown = [r for r in (roles or []) if r not in ROLES]
    if unknown:
        raise ValidationFailed(
            f"Unknown role: {', '.join(unknown)}. Allowed roles are {', '.join(ROLES)}.",
            field_errors={"roles": ["Choose from the available roles."]},
        )


class CompanyMembership(BaseModel, ActivationMixin):
    user = models.ForeignKey(User, on_delete=models.RESTRICT, related_name="memberships")
    company = models.ForeignKey(
        "companies.Company", on_delete=models.RESTRICT, related_name="memberships"
    )
    roles = ArrayField(models.CharField(max_length=32), default=list, blank=True)
    departments = models.ManyToManyField(
        "masters.Department", blank=True, related_name="memberships"
    )
    is_default = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(is_default=True),
                name="membership_one_default_per_user",
            ),
            models.UniqueConstraint(
                fields=["user", "company"],
                condition=Q(status="active"),
                name="membership_unique_active_user_company",
            ),
        ]

    def save(self, *args, **kwargs):
        validate_roles(self.roles)
        self.roles = sorted(set(self.roles or []))
        super().save(*args, **kwargs)


class LoginThrottle(models.Model):
    """Failed-login counter and lock for one IP address or one (hashed) email (C03).

    Kept here rather than in ``core.ratelimit`` because the rule is "lock for 15 minutes from the
    fifth failure inside 5 minutes", which fixed windows cannot express exactly (AS-65).
    """

    SCOPE_IP = "ip"
    SCOPE_EMAIL = "email"
    SCOPE_PASSWORD = "pwchange"  # wrong current password on password change, per user id

    scope = models.CharField(max_length=8)
    key = models.CharField(max_length=128)  # the IP, or the keyed hash of the normalised email
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField()
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "key"], name="loginthrottle_unique")
        ]


class PasswordResetToken(models.Model):
    """A single-use, 30-minute reset link (C04). Only the keyed hash of the token is stored."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    user = models.ForeignKey(User, on_delete=models.RESTRICT, related_name="reset_tokens")
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)
