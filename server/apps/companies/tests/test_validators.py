import pytest

from apps.companies import validators
from core.errors import ValidationFailed


@pytest.mark.parametrize(
    "raw", ["*.vdtc.co.in", "vdtc", "https://vdtc.co.in", "a@vdtc.co.in", "-x.co.in", ""]
)
def test_bad_domains_refused(raw):
    with pytest.raises(ValidationFailed):
        validators.normalize_domain(raw)


def test_domains_lowercased_deduped_sorted():
    assert validators.normalize_domains([" VDTC.co.in ", "vdtc.co.in", "a.example.com"]) == [
        "a.example.com",
        "vdtc.co.in",
    ]


def test_origin_normalised_and_https_only_in_prod(settings):
    assert validators.normalize_origin("HTTPS://VDTC.co.in:443/") == "https://vdtc.co.in"
    assert validators.normalize_origin("http://localhost:5173") == "http://localhost:5173"
    with pytest.raises(ValidationFailed):
        validators.normalize_origin("http://vdtc.co.in")
    with pytest.raises(ValidationFailed):
        validators.normalize_origin("https://vdtc.co.in/path")
    settings.IS_PROD = True
    with pytest.raises(ValidationFailed):
        validators.normalize_origin("http://localhost:5173")


def test_brand_tokens_validated():
    merged = validators.normalize_brand_tokens({"primary": "#000000"}, {"accent": "#e8692e"})
    assert merged == {"primary": "#000000", "accent": "#E8692E"}
    with pytest.raises(ValidationFailed):
        validators.normalize_brand_tokens({}, {"primary": "red"})
    with pytest.raises(ValidationFailed):
        validators.normalize_brand_tokens({}, {"bodyFont": "Comic Sans"})
    with pytest.raises(ValidationFailed):
        validators.normalize_brand_tokens({}, {"evil": "x"})
