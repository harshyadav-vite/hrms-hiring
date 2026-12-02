LABELS: dict[str, str] = {
    "candidates.otp.sent": "Verification code sent to {masked_email}",
    "candidates.otp.verified": "Verification code accepted for {masked_email}",
    "candidates.otp.refused_blacklisted": (
        "Verification code refused (blocked address {masked_email})"
    ),
    "candidates.device.forgotten": "Trusted browsers forgotten ({devices})",
}
