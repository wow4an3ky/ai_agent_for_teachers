from app.database.models.enums import EmailAuthStatus as S
from app.services.email_auth import evaluate_sender_auth

GOOD = (
    "mx.google.com;\n"
    " dkim=pass header.i=@example.com header.s=sel header.b=abc;\n"
    " spf=pass (google.com: domain of ivan@example.com designates 1.2.3.4 as permitted sender)"
    " smtp.mailfrom=ivan@example.com;\n"
    " dmarc=pass (p=NONE sp=NONE dis=NONE) header.from=example.com"
)


def status(headers, sender="ivan@example.com"):
    return evaluate_sender_auth(headers, sender)[0]


def test_dmarc_pass_is_verified():
    assert status([GOOD]) == S.VERIFIED


def test_spf_and_dkim_pass_without_dmarc_is_verified():
    h = ("mx.google.com; dkim=pass header.d=example.com; "
         "spf=pass smtp.mailfrom=ivan@example.com")
    assert status([h]) == S.VERIFIED


def test_all_fail_is_failed():
    h = "mx.google.com; spf=fail smtp.mailfrom=ivan@example.com; dkim=none; dmarc=fail header.from=example.com"
    assert status([h]) == S.FAILED


def test_misaligned_domains_are_not_verified():
    # Письмо «от example.com», но SPF/DKIM пройдены для чужого домена
    h = ("mx.google.com; dkim=pass header.d=evil.test; spf=pass smtp.mailfrom=bot@evil.test; "
         "dmarc=fail header.from=example.com")
    assert status([h]) == S.FAILED


def test_dmarc_pass_for_other_from_domain_is_not_enough():
    h = "mx.google.com; dmarc=pass header.from=evil.test"
    assert status([h], sender="ivan@example.com") == S.FAILED


def test_header_from_untrusted_server_is_ignored():
    forged = "evil.example; dmarc=pass header.from=example.com"
    assert status([forged]) == S.UNKNOWN


def test_forged_header_does_not_override_real_failure():
    real = "mx.google.com; spf=fail smtp.mailfrom=ivan@example.com; dmarc=fail header.from=example.com"
    forged = "evil.example; dmarc=pass header.from=example.com"
    assert status([forged, real]) == S.FAILED


def test_no_headers_is_unknown():
    assert status([]) == S.UNKNOWN


def test_subdomain_counts_as_aligned():
    h = "mx.google.com; dmarc=pass header.from=mail.example.com"
    assert status([h], sender="ivan@example.com") == S.VERIFIED
