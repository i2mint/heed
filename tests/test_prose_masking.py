"""Masking of a note the person reads before it is sent (the assistant's preview)."""

import asyncio
import time

import pytest

from heed import StoreSink
from heed._prose import mask_prose
from heed.connector import mk_feedback_tool

# ------------------------------------------------ one example per rule: what goes


@pytest.mark.parametrize(
    "text, expected",
    [
        # phone numbers written the national way
        ("call 06 39 98 01 23 today", "call [phone] today"),
        ("call 06.39.98.01.23, or 0639980123.", "call [phone], or [phone]."),
        ("office: 030 2312501", "office: [phone]"),
        ("office (030) 231 25 012", "office [phone]"),
        ("ring 020 7946 0958 or 07700 900123", "ring [phone] or [phone]"),
        ("bel 06-39980123", "bel [phone]"),
        ("bureau 02 123 45 67", "bureau [phone]"),
        ("le 24 06 39 98 01 23, ou 089 / 231 25 01", "le 24 [phone], ou [phone]"),
        ("0033 6 39 98 01 23", "[phone]"),
        # bank account numbers
        ("to FR76 3000 6000 0112 3456 7890 189 now", "to [iban] now"),
        ("iban: DE89370400440532013000", "iban: [iban]"),
        (
            "DE89 3704 0044 0532 0130 00 GB82 WEST 1234 5698 7654 32 OK",
            "[iban] [iban] OK",
        ),
        # credentials
        ("it said Bearer abcdef123456", "it said Bearer [redacted]"),
        ("header Basic dXNlcjpwYXNz", "header Basic [redacted]"),
        (
            "token 123e4567-e89b-42d3-a456-426614174000",
            "token [redacted]",
        ),
        (
            "token=abc and access_token: xyz",
            "token=[redacted] and access_token: [redacted]",
        ),
        ("authToken=abc, x-auth: k1", "authToken=[redacted], x-auth: [redacted]"),
        (
            "password=hunter2 client_secret=s",
            "password=[redacted] client_secret=[redacted]",
        ),
        ("Authorization: Bearer abc", "Authorization: [redacted]"),
        ("key sk_live_abcdefghij1234", "key [key]"),
        ("id 3f2a9c1e8b7d6a5f4e3d2c1b0a9f8e7d", "id [id]"),
        # people and machines
        ("ana.b+x@example.co.uk wrote", "[email] wrote"),
        ("from 192.0.2.20 and 2001:db8::1", "from [ip] and [ip]"),
        ("a release on 192.0.2.20", "a release on [ip]"),
        ("card 4111-1111-1111-1111 ok", "card [card] ok"),
        ("card 3056 930902 5904 ok", "card [card] ok"),
        ("+33 6 39 98 01 23", "[phone]"),
        ("at /home/ana/app.js", "at /home/[user]/app.js"),
    ],
)
def test_secrets_and_personal_data_go(text, expected):
    assert mask_prose(text) == expected


# ---------------------------------------------- the same rules: what stays as written


@pytest.mark.parametrize(
    "text",
    [
        # not phone numbers
        "on 04.05.2026 12:30, then 01-12-2026 and 05/12/2026 14 30",
        "order 000123456, page 012, 0.5 to 0.75",
        # not bank account numbers
        "FR76 3000 6000 0112 3456 7890 188 has a typo",
        "room AB12 and the CO22 report were mixed up",
        # words after a scheme's name, and keys that only contain one
        "the basic plan, a weekly digest email, the token limit, bearer token",
        "author: Ana, authority: Paris, tokens: 1200, authenticated: yes",
        # references and versions
        "record 123e4567-e89b-42d3-a456-426614174000 is wrong",
        "see annual-report-2026-final-version-for-review-q3",
        "version 1.2.3.4, v1.2.3.4, from version 1.2.3.4 to 1.2.3.5",
        "build 300.1.2.3",
        # company numbers that pass a card's check digit
        "company 123 456 789 00015",
        "company 12345678900015",
        "SIRET 361 234 567 00010 and SIRET: 36123456700010",
        "order 1234567890123, 2024-10-20, 12:30:45, std::vector",
    ],
)
def test_what_a_correction_needs_stays(text):
    assert mask_prose(text) == text


# ---------------------------------------------------------------------------- URLs


@pytest.mark.parametrize(
    "url",
    [
        "https://app.example/search?q=late+trains&country=FR&page=2",
        "https://app.example/orders/4217/lines/INV-2026-000123",
        "https://app.example/r/123e4567-e89b-42d3-a456-426614174000?path=docs/2026/q3",
        "https://app.example/list?state=CA&author=ana&empty=&flag",
        "https://app.example/caf%C3%A9?q=th%C3%A9%20vert",
    ],
)
def test_a_url_keeps_what_it_asks_for(url):
    assert mask_prose(f"see {url} please") == f"see {url} please"


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://u:pw@app.example/a#top", "https://app.example/a"),
        (
            "https://app.example/a?token=abc&page=2",
            "https://app.example/a?token=[redacted]&page=2",
        ),
        (
            "https://app.example/cb?code=4/0AbC&state=x9",
            "https://app.example/cb?code=[redacted]&state=[redacted]",
        ),
        ("https://app.example/a?k=9f8e7d6c5b4a3f2e", "https://app.example/a?k=[id]"),
        ("https://app.example/a?9f8e7d6c5b4a3f2e", "https://app.example/a?[id]"),
        (
            "https://app.example/a?PHPSESSID=q1w2e3r4",
            "https://app.example/a?PHPSESSID=[redacted]",
        ),
        (
            "https://app.example/reset/9f8e7d6c5b4a3f2e;s=1",
            "https://app.example/reset/[id]",
        ),
        ("https://app.example/r/AbCdEfGhIjKlMn%2FOpQrSt", "https://app.example/r/[id]"),
        ("https://app.example/@ana/x", "https://app.example/[user]/x"),
        (
            "https://app.example/a?to=ana%2540example.com",
            "https://app.example/a?to=[email]",
        ),
        (
            "https://app.example/a?tel=06+39+98+01+23",
            "https://app.example/a?tel=[phone]",
        ),
        (
            "https://app.example/go?next=https%3A%2F%2Fb.example%2Fx%3Ftoken%3Dabc",
            "https://app.example/go?next=https://b.example/x%3Ftoken%3D[redacted]",
        ),
    ],
)
def test_a_url_loses_secrets_and_personal_data(url, expected):
    assert mask_prose(url) == expected


# -------------------------------------------------------------------------- limits


@pytest.mark.parametrize(
    "hostile",
    [
        "auth-" * 400,
        "06 " * 700,
        "FR76 " * 400,
        "fr76" * 500,
        "version 1.2.3.4 " * 125,
        "https://a.example/?u=" * 95,
        "https://a.example/?u=%" + "25" * 980,
        "Bearer " * 280,
        "a=" * 1000,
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
