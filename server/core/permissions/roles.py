"""Role names. Kept free of Django model imports so models can validate against them."""

ROLES: tuple[str, ...] = ("hr_admin", "recruiter", "hiring_manager", "panel_member")
TECHNICAL_ADMIN_ROLE = "technical_admin"  # never stored on a membership: derived from the user flag
ROLE_CHOICES = [(r, r.replace("_", " ").title()) for r in ROLES]
