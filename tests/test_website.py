import pytest

from app.website import domain_of


@pytest.mark.parametrize(
    ("typed", "domain"),
    [
        ("acme.com", "acme.com"),
        ("  https://www.Acme.com/about?x=1#team ", "acme.com"),
        ("http://acme.com:8080", "acme.com"),
        ("acme.com.", "acme.com"),
        ("app.acme.co.uk", "app.acme.co.uk"),
        ("bücher.de", "xn--bcher-kva.de"),
        ("linkedin.com", "linkedin.com"),
    ],
)
def test_different_spellings_give_one_domain(typed, domain):
    assert domain_of(typed) == domain


@pytest.mark.parametrize(
    "typed",
    [
        "", "n/a", "acme", "not a website", "https://", "https://[bad", "a..com", "-a.com",
        "ftp://acme.com", "javascript:alert(1)", "user:pass@acme.com",
        "localhost", "db.internal", "127.0.0.1", "http://169.254.169.254/", "[::1]", "1.2.3",
        "https://www.linkedin.com/company/acme", "en.wikipedia.org/wiki/Acme",
    ],
)  # fmt: skip
def test_unusable_or_internal_addresses_are_refused(typed):
    assert domain_of(typed) is None
