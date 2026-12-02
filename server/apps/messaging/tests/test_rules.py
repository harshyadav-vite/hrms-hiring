import pytest

from apps.messaging import redaction, rules
from core.messaging import EMAIL_TYPES

pytestmark = pytest.mark.django_db


def test_every_email_type_is_declared_so_a_new_type_must_decide():
    assert set(rules.TYPE_RULES) == set(EMAIL_TYPES)


def test_secret_bearing_types_are_declared_and_never_replayed():
    secret = {t for t, r in rules.TYPE_RULES.items() if r.contains_secret}
    assert secret == {"staff_password_reset", "otp_code"}
    assert rules.TYPE_RULES["staff_password_reset"].resend == rules.REGENERATE
    assert rules.TYPE_RULES["otp_code"].resend == rules.REFUSE
    for t in secret:
        assert rules.TYPE_RULES[t].resend != rules.REPLAY
        assert redaction.body_is_hidden(t)
        assert "live-secret" not in redaction.redact_body(t, "<p>live-secret</p>")


def test_candidate_types_other_than_codes_replay_and_show_their_body():
    for t in EMAIL_TYPES[:10]:
        if t == "otp_code":
            continue
        assert rules.TYPE_RULES[t].resend == rules.REPLAY and not rules.contains_secret(t)


def test_an_undeclared_type_is_treated_as_secret_and_not_resendable():
    rule = rules.rule_for("some_future_type")
    assert rule.contains_secret and rule.resend == rules.REFUSE
