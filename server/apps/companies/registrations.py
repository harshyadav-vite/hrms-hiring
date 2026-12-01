"""Hooks into core registries (CONTRACTS 4.23, 4.16). Imported by ``CompaniesConfig.ready``."""

from __future__ import annotations

from core import registries


def _logo_access(ctx, document, action: str) -> bool:
    """Staff may view their company's logo; saving or printing it needs ``companies.manage``.
    Anonymous readers use the public logo endpoint only (never a file URL)."""
    if ctx is None or getattr(ctx, "company", None) is None:
        return False
    if document.company_id != ctx.company.pk:
        return False
    return action == "view" or ctx.has("companies.manage")


registries.document_access.register("company.logo", _logo_access)
registries.file_rules.register(
    "company.logo", registries.FileRules(allowed=frozenset({"png", "jpg"}), max_bytes=1024 * 1024)
)


# --- messaging: sender resolver and the real SMTP + IMAP transport (CONTRACTS 4.16) -------------


def resolve_sender(company_id, sender_id):
    """The company's approved sender (``sender_id``, or its default) with the mail server settings.

    Only an active sender of *this* company resolves: an id from another company, a deactivated
    sender or an unknown id gives None (the pipeline then fails the message with NO_SENDER).
    """
    from apps.companies.models import SenderAddress, SmtpConfig
    from core.messaging.registry import SenderCredentials

    senders = SenderAddress.objects.filter(company_id=company_id, status="active")
    if sender_id:
        sender = senders.filter(pk=sender_id).first()
    else:
        sender = senders.filter(is_default=True).first()
    if sender is None:
        return None
    config = SmtpConfig.objects.filter(company_id=company_id).first()
    smtp_cfg: dict = {}
    imap_cfg = None
    secret: dict = {}
    if config is not None:
        smtp_cfg = {
            "host": config.smtp_host,
            "port": config.smtp_port,
            "security": config.smtp_security,
        }
        imap_cfg = {
            "host": config.imap_host,
            "port": config.imap_port,
            "security": config.imap_security,
            "sent_folder": config.imap_sent_folder,
        }
        smtp_user, smtp_pw = config.smtp_username, config.smtp_password or ""
        imap_user = config.imap_username or config.smtp_username
        imap_pw = config.imap_password or config.smtp_password or ""
        if sender.login_username:  # the mailbox login differs from the company login
            smtp_user = imap_user = sender.login_username
            smtp_pw = imap_pw = sender.login_password or ""
        secret = {
            "smtp_username": smtp_user,
            "smtp_password": smtp_pw,
            "imap_username": imap_user,
            "imap_password": imap_pw,
        }
    return SenderCredentials(
        sender_id=sender.pk,
        from_email=sender.from_email,
        from_name=sender.from_name,
        smtp=smtp_cfg,
        imap=imap_cfg,
        secret=secret,
    )


def register_messaging() -> None:
    from apps.companies.integrations.smtp import transport_factory
    from core.messaging import registry

    registry.register_sender_resolver(resolve_sender)
    registry.register_transport("smtp", transport_factory)


register_messaging()
