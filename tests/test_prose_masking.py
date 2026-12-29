"""Masking of a note the person reads before it is sent (the assistant's preview)."""

import asyncio
import time

import pytest

from heed import StoreSink
from heed._prose import mask_prose
from heed.connector import mk_feedback_tool

# ------------------------------------------------------ what goes, one rule a line


@pytest.mark.parametrize(
    "text, expected",
    [
        # phone numbers written the national way
        ("call 06 39 98 01 23 today", "call [phone] today"),
        ("call 06.39.98.01.23, or 0639980123.", "call [phone], or [phone]."),
        ("06\u00a039\u00a098\u00a001\u00a023", "[phone]"),
        ("06/39/98/01/23", "[phone]"),
        ("le 24 06 39 98 01 23", "le 24 [phone]"),
        ("office: 030 2312501", "office: [phone]"),
        ("open 08.30-17.30 030 2312501", "open 08.30-17.30 [phone]"),
        ("open 08.30-17.30 020 7946 0958", "open 08.30-17.30 [phone]"),
        ("call 02.12-24.56 7890", "call [phone]"),
        ("call 02.12-24.56 7890.", "call [phone]."),
        ("call 02.12-24.56/78.", "call [phone]."),
        ("call 02.12-24.56 07 89", "call [phone] 89"),
        ("open 08.30-12.30 4111111111111111.", "open [phone] [card]."),
        ("02.56-07.00 03.00-02.00 3782 822463 10005", "02.56-07.00 03.00-02.[card]"),
        ("call 02.12-24.56\u00a07890", "call [phone]"),
        ("call 02.12-24.56 0789", "call [phone]"),
        ("call 02.12-24.56.78", "call [phone]"),
        ("order id: 06 12 34 56 78", "order id: [phone]"),
        ("ticket nr. 06 12 34 56 78", "ticket nr. [phone]"),
        ("office (030) 231 25 012", "office [phone]"),
        ("office 030 / 231 25 01", "office [phone]"),
        ("ring 020 7946 0958 or 07700 900123", "ring [phone] or [phone]"),
        ("ring 07700900123", "ring [phone]"),
        ("bel 06 3998 0123, 06-39980123", "bel [phone], [phone]"),
        ("bureau 02 399 80 12 of 0470/39.98.01", "bureau [phone] of [phone]"),
        ("0033 6 39 98 01 23", "[phone]"),
        # bank account numbers
        ("to FR76 3000 6000 0112 3456 7890 189 now", "to [iban] now"),
        ("iban: DE89370400440532013000", "iban: [iban]"),
        ("de89370400440532013000", "[iban]"),
        ("DE89-3704-0044-0532-0130-00", "[iban]"),
        ("DE 89 3704 0044 0532 0130 00", "[iban]"),
        ("DE89\u00a03704\u00a00044\u00a00532\u00a00130\u00a000", "[iban]"),
        ("IBANDE89370400440532013000", "IBAN[iban]"),
        ("DE89 3704 0044 0532 0130 00 GB82 WEST 1234 5698 7654 32", "[iban] [iban]"),
        # credentials after a scheme's name
        ("Bearer abc123", "Bearer [redacted]"),
        ("bearer abc123", "bearer [redacted]"),
        ("Bearer qwertyuiop", "Bearer [redacted]"),
        ("Basic YTpi", "Basic [redacted]"),
        ("Basic dXNlcjpwYXNzd29yZA==", "Basic [redacted]"),
        ("digest 9f8e7d6c5b", "digest [redacted]"),
        ("token abc-123-def-4567", "token [redacted]"),
        ("token 483920", "token [redacted]"),
        ("token 4839", "token [redacted]"),
        ("my token 483 920.", "my token [redacted]."),
        ("token\u00a0483\u00a0920", "token\u00a0[redacted]"),
        # a longer number after the word goes whole
        ("token 4111 1111 1111 1111", "token [card]"),
        ("token 0612 34 56 78", "token [phone]"),
        ("token 555 123 4567", "token [phone]"),
        ("token 0033 (0)6 12 34 56 78", "token [phone]"),
        ("token 0470 / 123456", "token [phone]"),
        ("token 2001:db8::1", "token [ip]"),
        ("token 4839@example.com", "token [email]"),
        ("token 4839-abcd-efgh", "token [redacted]"),
        ("Bearer 4839.abcdef.ghijkl", "Bearer [redacted]"),
        ("token: 1234-abcd-5678-efgh", "token: [redacted]"),
        ("token=4839!hunter", "token=[redacted]"),
        ("x-token: 48392/QwErTyUi", "x-token: [redacted]"),
        ("token hf_" + "AbCdEfGhIjKlMnOpQr" * 2, "token [redacted]"),
        ("token 123e4567-e89b-42d3-a456-426614174000", "token [redacted]"),
        # settings
        ("token=abc", "token=[redacted]"),
        ("access_token: xyz", "access_token: [redacted]"),
        ("authToken=abc", "authToken=[redacted]"),
        ("x-auth: k1", "x-auth: [redacted]"),
        ("AUTHKEY=k1", "AUTHKEY=[redacted]"),
        ("GITHUB_TOKEN2=zq", "GITHUB_TOKEN2=[redacted]"),
        ("API_TOKENS=zq", "API_TOKENS=[redacted]"),
        ('"authentication": "zq"', '"authentication": "[redacted]"'),
        ("password=hunter2", "password=[redacted]"),
        ("Authorization: Bearer abc", "Authorization: [redacted]"),
        # keys and long runs
        ("key sk_live_abcdefghij1234", "key [key]"),
        ("aws wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "aws [key]"),
        ("eyJhbGciOiJ9.eyJzdWIiOiJ9.sig_nature", "[jwt]"),
        ("id 3f2a9c1e8b7d6a5f4e3d2c1b0a9f8e7d", "id [id]"),
        ("abcd-1234-efgh-5678-ijkl-9012-mnop", "[id]"),
        # people and machines
        ("ana.b+x@example.co.uk wrote", "[email] wrote"),
        ("from 192.0.2.20", "from [ip]"),
        ("from 2001:db8::1", "from [ip]"),
        ("a release on 192.0.2.20", "a release on [ip]"),
        ("version 1.2.3 and 192.0.2.20", "version 1.2.3 and [ip]"),
        ("version 1.2.3.4 and 192.0.2.20", "version 1.2.3.4 and [ip]"),
        ("version 1.2.3.4 to 192.0.2.20", "version 1.2.3.4 to [ip]"),
        ("version 11.4 and 10.0.0.12", "version 11.4 and [ip]"),
        ("version 127.1 and 127.0.0.1", "version 127.1 and [ip]"),
        ("version 172.1 and 172.16.0.1", "version 172.1 and [ip]"),
        ("version 3.1 and 5.0.0.1", "version 3.1 and [ip]"),
        ("release 192.168.1 and 192.168.1.4", "release 192.168.1 and [ip]"),
        ("card 4111-1111-1111-1111 ok", "card [card] ok"),
        ("card 3056 930902 5904 ok", "card [card] ok"),
        ("ssn 123-45-6789", "ssn [ssn]"),
        ("+33 6 39 98 01 23", "[phone]"),
        ("415-555-0123", "[phone]"),
        ("at /home/ana/app.js", "at /home/[user]/app.js"),
    ],
)
def test_secrets_and_personal_data_go(text, expected):
    assert mask_prose(text) == expected


# ---------------------------------------------------- what stays, one reason a line


@pytest.mark.parametrize(
    "text",
    [
        # dates, amounts, and numbers named as something else
        "on 04.05.2026 12:30",
        "on 05/12/2026 14 30",
        "from 01-12-2026 to 02-12-2026",
        "order 000123456",
        "Invoice 0123456789",
        "facture n° 0123456789",
        "order number 0123456789",
        "order nr 0123456789",
        "order id 0123456789",
        "open 08.30-12.30 13.30-17.30",
        "open 08.30-12.30 01.30-05.30",
        "open 08.30-12.30 13.30-17.30.",
        "SIREN 055 501 234",
        "Bestellnummer: 0301234567",
        "ref 12 0123 456 789",
        "code A-0123456789",
        # not bank account numbers
        "FR76 3000 6000 0112 3456 7890 188",
        "de12f3a4-1b2c-4d5e-8f90-1234567890ab",
        "room AB12 is not the one that we booked for the day",
        # words after a scheme's name
        "the basic plan",
        "the basic B2B plan",
        "a weekly digest email",
        "the token limit",
        "max token 4096",
        "max-token 4096",
        "token 128 000",
        "token 1024 of 2048",
        "used token 128 000 of 200 000",
        "token 1.5.0",
        "a Bearer token",
        "the bearer presents it",
        # keys that only contain a sensitive word
        "author: Ana",
        "authority: Paris",
        "authenticated: yes",
        "secretary: Ana",
        "tokens: 1200",
        "max_tokens=4096",
        "token_count: 5",
        # references and versions
        "record 123e4567-e89b-42d3-a456-426614174000",
        "annual-report-2026-final-version-for-review-q3",
        "version 1.2.3.4",
        "v1.2.3.4",
        "from version 1.2.3.4 to 1.2.3.5",
        "from version 1.2.3 to 1.2.3.4",
        "versions 1.2, 1.3.0 and 2.0.0.1",
        "from version 1.2.3.4 to 3.0.0.0",
        "Version 1.2.3.4 und 1.2.3.5",
        "engine 300.1.2.3",
        # company numbers that pass a card's check digit
        "company 12345678900015",
        "company 361 234 567 00010",
        "SIRET: 36123456700010",
        "order 1234567890123, 2024-10-20, 12:30:45, std::vector",
    ],
)
def test_what_a_correction_needs_stays(text):
    assert mask_prose(text) == text


# ---------------------------------------------------------------------------- URLs

A = "https://app.example"
UUID = "123e4567-e89b-42d3-a456-426614174000"


@pytest.mark.parametrize(
    "path",
    [
        "/search?q=late+trains&country=FR&page=2",
        "/orders/4217/lines/INV-2026-000123",
        "/orders/123e4567-e89b-42d3-a456-426614174000?path=docs/2026/q3",
        "/id/LEGIARTI000006419320?ref=CMD20261224017",
        "/abs/2301.12345v2",
        "/list?state=CA&author=ana&reset=1&country_code=FR&empty=&flag",
        "/releases/1.2.3.4/notes?version=1.2.3.4",
        "/caf%C3%A9?q=th%C3%A9%20vert",
        "/wiki/Paris#Histoire",
        "/wiki/Verwaltungsgerichtshof_Baden-Wuerttemberg?compass=north",
        "/map/@48.85,2.35,12z?at=2026-12-24T10:00:00Z",
        "/list?confirmation=yes&2fa=on&compass=north&monkey=ab12&pass_rate=0.8",
        "/#/orders/4217?page=2",
        "/go?next=/orders/4217?page=2",
    ],
)
def test_a_url_keeps_what_it_asks_for(path):
    assert mask_prose(f"see {A}{path}.") == f"see {A}{path}."
    assert mask_prose(f"is it {A}{path}?") == f"is it {A}{path}?"


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/a?token=abc&page=2", "/a?token=[redacted]&page=2"),
        ("/a?user[password]=abc", "/a?user[password]=[redacted]"),
        ("/a?user%5Bpassword%5D=abc", "/a?user%5Bpassword%5D=[redacted]"),
        ("/a?PHPSESSID=q1w2e3r4", "/a?PHPSESSID=[redacted]"),
        ("/a?accessKey=q1", "/a?accessKey=[redacted]"),
        ("/a?pw=sunshine", "/a?pw=[redacted]"),
        ("/a?passPhrase=sunshine", "/a?passPhrase=[redacted]"),
        ("/a?user_pass=sunshine", "/a?user_pass=[redacted]"),
        ("/a?pin_code=4839", "/a?pin_code=[redacted]"),
        ("/a?authenticity_token=abc", "/a?authenticity_token=[redacted]"),
        ("/a?otp_code=483920", "/a?otp_code=[redacted]"),
        ("/a?invite=a1b2c3", "/a?invite=[redacted]"),
        ("/a?totp=483920", "/a?totp=[redacted]"),
        ("/a?2fa=483920", "/a?2fa=[redacted]"),
        ("/a?totpCode=483920", "/a?totpCode=[redacted]"),
        ("/a?one_time_code=483920", "/a?one_time_code=[redacted]"),
        ("/a?email_code=483920", "/a?email_code=[redacted]"),
        ("/a?confirmation=483920", "/a?confirmation=[redacted]"),
        ("/a?activation=483920", "/a?activation=[redacted]"),
        ("/a?oobCode=q1w2", "/a?oobCode=[redacted]"),
        ("/a?userpass=sunshine", "/a?userpass=[redacted]"),
        ("/a?pass1=sunshine&pass2=x", "/a?pass1=[redacted]&pass2=[redacted]"),
        ("/a?pwConfirm=sunshine", "/a?pwConfirm=[redacted]"),
        ("/a?motdepasse=soleil", "/a?motdepasse=[redacted]"),
        ("/a?kennwort=sonne", "/a?kennwort=[redacted]"),
        ("/a?contrasena=sol", "/a?contrasena=[redacted]"),
        ("/a?contrase%C3%B1a=sol", "/a?contrase%C3%B1a=[redacted]"),
        (f"/a?appkey={UUID}", "/a?appkey=[redacted]"),
        (f"/a?accesskey={UUID}", "/a?accesskey=[redacted]"),
        (f"/a?licensekey={UUID}", "/a?licensekey=[redacted]"),
        ("/a?verification_code=483920", "/a?verification_code=[redacted]"),
        ("/cb?code=4/0AbC&state=x9", "/cb?code=[redacted]&state=[redacted]"),
        # a token as a value, a key, a path segment, or inside a longer value
        ("/a?k=9f8e7d6c5b4a3f2e", "/a?k=[id]"),
        ("/a?9f8e7d6c5b4a3f2e", "/a?[id]"),
        ("/a?k=hf_" + "AbCdEfGhIjKlMnOpQr" * 2, "/a?k=[id]"),
        ("/a?k=user:9f8e7d6c5b4a3f2e", "/a?k=user:[id]"),
        ("/a?k=Ab9+Cd8/Ef7+Gh6/Ij5==", "/a?k=[id]"),
        ("/f/9f8e7d6c5b4a3f2e;s=1", "/f/[id]"),
        ("/r/AbCdEfGhIjKlMn%2FOpQrSt", "/r/[id]"),
        # a link that lets its holder in
        ("/reset/123e4567-e89b-42d3-a456-426614174000", "/reset/[id]"),
        ("/reset?t=123e4567-e89b-42d3-a456-426614174000", "/reset?t=[redacted]"),
        ("/verify-email/483920", "/verify-email/[id]"),
        # people
        ("/@ana/x", "/[user]/x"),
        ("/a?to=ana%2540example.com", "/a?to=[email]"),
        ("/a?tel=06+39+98+01+23", "/a?tel=[phone]"),
        # the fragment, and an address inside an address
        ("/a#access_token=abc", "/a#access_token=[redacted]"),
        ("/a#code=q1", "/a#code=[redacted]"),
        ("/#/reset/a1b2c3", "/#/reset/[id]"),
        ("/a?next=/cb?t=9f8e7d6c5b4a3f2e", "/a?next=/cb?t=[id]"),
        ("/a?next=%2Fcb%3Fcode%3Dq1", "/a?next=/cb?code=[redacted]"),
        (
            "/a?next=https%3A%2F%2Fb.example%2Fx%3Ftoken%3Dabc",
            "/a?next=https://b.example/x?token=[redacted]",
        ),
        (
            f"/a?u={A}/a?u={A}/a?u={A}/a?u={A}/a?u=1",
            f"/a?u={A}/a?u={A}/a?u={A}/a?u=[redacted]",
        ),
    ],
)
def test_a_url_loses_secrets_and_personal_data(path, expected):
    assert mask_prose(A + path) == A + expected


def test_a_url_loses_its_credentials():
    assert mask_prose("https://u:pw@app.example/a") == f"{A}/a"


def test_an_address_that_cannot_be_read_goes_whole():
    assert mask_prose("see https://[bad now") == "see [redacted] now"


# -------------------------------------------------------------------------- limits


@pytest.mark.parametrize(
    "hostile",
    [
        "auth-" * 400,
        "06 " * 700,
        "FR76 " * 400,
        "fr76" * 500,
        "version 1.2.3.4 " * 125,
        "version " + "1.2 " * 490,
        "token 483 " * 200,
        "https://a.example/?u=" * 95,
        "https://a.example/?u=%" + "25" * 980,
        "Bearer " * 280,
        "a=" * 1000,
        "https://a.example/#" * 100,
        "https://a.example/?" + "a[token" * 280,
        "https://a.example/?" + "a_" * 990 + "=1",
        "DE89-37 " * 250,
        "0470/12.34.56" * 150,
        "https://a.example/\ud800ana@example.com",
    ],
)
def test_masking_is_quick_on_hostile_input(hostile):
    start = time.perf_counter()
    for _ in range(20):
        mask_prose(hostile)
    assert time.perf_counter() - start < 2.0


# ------------------------------------------------------------------------- the tool


def test_the_preview_shows_the_version_and_the_record_and_hides_the_secret():
    tool = mk_feedback_tool(StoreSink({}), server="demo", consent="preview")
    preview = asyncio.run(
        tool(
            summary="Wrong total in version 1.2.3.4",
            what_happened="https://app.example/orders/4217?country=FR&token=abc123",
            user_words="Call me on 06 39 98 01 23",
        )
    )
    shown = preview["will_send"]["title"] + preview["will_send"]["text"]
    assert "version 1.2.3.4" in shown
    assert "/orders/4217?country=FR&token=[redacted]" in shown
    assert "abc123" not in shown and "98 01 23" not in shown


def test_text_nobody_reads_first_gets_the_stricter_rules():
    store = {}
    tool = mk_feedback_tool(StoreSink(store), server="demo", consent="none")
    sent = asyncio.run(tool(summary="Wrong", what_happened=f"{A}/orders/4217?name=Ana"))
    (report,) = store.values()
    assert sent["sent"] and f"{A}/orders/[id]?name=[redacted]" in report


def test_a_redactor_of_the_hosts_own_is_used_in_every_mode():
    for consent in ("preview", "none"):
        store = {}
        tool = mk_feedback_tool(
            StoreSink(store), server="demo", consent=consent, redactor=str.upper
        )
        answer = asyncio.run(tool(kind="idea", summary="add csv"))
        assert "ADD CSV" in str(answer) + "".join(store.values())
