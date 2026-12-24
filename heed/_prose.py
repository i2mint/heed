"""Masking for text a person reads before it is sent (the ``give_feedback`` preview).

:mod:`heed.redact` masks console and network capture, which nobody reads first, so its
rules are greedy. A note about a wrong answer is different: the person sees the exact
text and says yes, and the note is useless without the version, the record or the page
it is about. :func:`mask_prose` starts from the same rules and swaps the ones that
take ordinary words, record ids and version numbers for narrower ones. Secrets, e-mail
addresses, phone numbers and card numbers still go.

It also masks IBANs and phone numbers written the national way, with a leading 0
(``06 12 34 56 78``, ``030 1234567``). Those two rules are here and not in ``redact.py``
because the widget's recorder, which mirrors that file, has no room left in its size
budget.

>>> mask_prose("In version 1.2.3.4 the basic plan of ana@example.com shows no author")
'In version 1.2.3.4 the basic plan of [email] shows no author'
>>> mask_prose("https://app.example/orders/4217?country=FR&token=abc123")
'https://app.example/orders/4217?country=FR&token=[redacted]'
"""

from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from heed.redact import (
    _CARD_CANDIDATE,
    _IPV4_RULE,
    _KEY_VALUE_RULE,
    _LONG_RUN_RULE,
    _RULES,
    _SCHEME_RULE,
    _URL_IN_TEXT,
    REDACTED,
    _is_sensitive_key,
    _looks_like_token,
    _luhn_ok,
    _Replacement,
    _Rule,
    _secret_value,
)

# ------------------------------------------------------------------- what is a secret

_UUID = re.compile(r"(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_CASE_CHANGE = re.compile(r"[a-z][A-Z]")
_MIN_KEY_LEN = 8  # after "Bearer": "hunter42", not "B2B" or "GPT4"
_MIN_CASED_LEN = 12  # case changing twice or more: "dXNlcjpwYXNz", not "JavaScript"
_MAX_ODD_PIECE = 3  # a reference's pieces are words, numbers, or short ("q3", "v2")


def _has_digit(text: str) -> bool:
    return any(c.isdigit() for c in text)


def _reads_as_reference(run: str) -> bool:
    """Whether ``run`` is a number, a UUID, or words and numbers joined by separators.

    >>> [_reads_as_reference(s) for s in ("4217", "INV-2026-000123", "report-q3-2026")]
    [True, True, True]
    >>> _reads_as_reference("9f8e7d6c5b4a3f2e")
    False
    """
    return bool(_UUID.fullmatch(run)) or all(
        len(piece) <= _MAX_ODD_PIECE or piece.isdigit() or piece.isalpha()
        for piece in re.split(r"[-_.]", run)
    )


def _is_opaque(text: str) -> bool:
    """Whether a piece of a URL is a token: like a request URL's, references aside.

    >>> [_is_opaque(s) for s in ("9f8e7d6c5b4a3f2e", "AbCdEfGhIjKlMnOpQrSt")]
    [True, True]
    >>> [_is_opaque(s) for s in ("4217", "INV-2026-000123", "settings")]
    [False, False, False]
    """
    if _has_digit(text) and _reads_as_reference(text):
        return False
    return _looks_like_token(text)


def _is_credential(scheme: str, value: str) -> bool:
    """Whether what follows an authorization ``scheme`` is a key, not the next word.

    >>> [_is_credential("bearer", s) for s in ("abcdef123456", "qwertyuiop", "token")]
    [True, True, False]
    >>> [_is_credential("basic", s) for s in ("dXNlcjpwYXNz", "plan", "JavaScript")]
    [True, False, False]
    """
    if value.endswith("=") or _UUID.fullmatch(value) or _is_opaque(value):
        return True
    if len(value) < _MIN_KEY_LEN:
        return False
    if value.isdigit() or (_has_digit(value) and not _reads_as_reference(value)):
        return True
    if scheme.lower() == "bearer":  # few words follow this one in a sentence
        return not value.lower().startswith(("auth", "token"))
    return len(value) >= _MIN_CASED_LEN and len(_CASE_CHANGE.findall(value)) > 1


# ------------------------------------------------------------------- narrower rules

_AUTH_OR_TOKEN = re.compile(r"(?i)auth|token")


def _is_secret_key(key: str) -> bool:
    """Whether the value of ``key`` is a secret, in a sentence as in a setting.

    As in ``redact.py``, except that "auth" and "token" count only as a word of the
    key or at the end of one.

    >>> [_is_secret_key(k) for k in ("token", "access_token", "authToken", "password")]
    [True, True, True, True]
    >>> [_is_secret_key(k) for k in ("author", "authority", "tokens", "page")]
    [False, False, False, False]
    """
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()
    return any(
        word.endswith(("auth", "token"))
        or word.startswith(("authtoken", "authkey", "authcode"))
        for word in re.split(r"[_-]", words)
    ) or _is_sensitive_key(_AUTH_OR_TOKEN.sub("", key))


def _mask_after_scheme(m: re.Match[str]) -> str:
    """``Bearer <credential>`` goes; "basic plan" and "token limit" stay."""
    scheme, space = m.group(1), m.group(2)
    value = m.group()[len(scheme + space) :].rstrip(".")
    return f"{scheme}{space}{REDACTED}" if _is_credential(scheme, value) else m.group()


def _mask_long_run(m: re.Match[str]) -> str:
    run = m.group()
    mixed = _has_digit(run) and any(c.isalpha() for c in run)
    return "[id]" if mixed and not _reads_as_reference(run) else run


# "version 1.2.3.4", "v1.2.3.4", "from version 1.2.3.4 to 1.2.3.5"
_VERSION_BEFORE = re.compile(
    r"(?i)(?:\b(?:versions?|ver|release|build)\.?(?: (?:is|was|number))?[ :=]*"
    r"(?:v?\d[\d.]*,? (?:(?:to|and|or|than) )?)*v?|\bv\.? ?)$"
)
_VERSION_WINDOW = 48  # characters before a dotted number that may name it a version


def _mask_ipv4(m: re.Match[str]) -> str:
    before = m.string[max(0, m.start() - _VERSION_WINDOW) : m.start()]
    is_address = all(int(part) <= 255 for part in m.group().split("."))
    return "[ip]" if is_address and not _VERSION_BEFORE.search(before) else m.group()


_NARROWER: dict[_Rule, _Replacement] = {
    _SCHEME_RULE: _mask_after_scheme,
    _KEY_VALUE_RULE: _secret_value(REDACTED, is_secret=_is_secret_key),
    _LONG_RUN_RULE: _mask_long_run,
    _IPV4_RULE: _mask_ipv4,
}

# ------------------------------------------------------- phone numbers with a leading 0

_NATIONAL_PHONE = re.compile(
    r"(?<![\w.+-])(?=(?:[ ()/.-]{0,3}\d){9})(?:"  # at least nine digits
    r"0[1-9]([ .-]?)\d\d(?:\1\d\d){3}"  # 06 12 34 56 78, 0612345678
    r"|(?<!\d[ /])(?:"  # the others: not in the middle of a longer number
    r"\(?0[1-9]\d{0,4}\)?(?: ?[/-] ?| )\d{6,8}"  # 030 1234567, 06-12345678
    r"|\(?0[1-9]\d{1,4}\)?(?: ?[/-] ?| )\d{2,4}(?:[ -]\d{2,4}){1,3}"  # 020 7946 0958
    r"|0[1-9][ /]\d{3}(?:[ .]\d\d){2}"  # 02 123 45 67
    r"|00[1-9]\d{0,2}[ .-][\d ().-]{6,16}\d"  # 0033 6 12 34 56 78
    r"))(?!\w)",
    re.ASCII,
)

# ------------------------------------------------------------------------------- IBANs

_IBAN = re.compile(
    r"(?<![A-Za-z0-9_-])[A-Za-z]{2}[0-9]{2}(?:[ \u00a0\u202f]?[A-Za-z0-9]){11,30}"
    r"(?![A-Za-z0-9])"
)
_MIN_IBAN_LEN = 15


def _iban_ok(compact: str) -> bool:
    """The IBAN check: the number, rearranged, is 1 modulo 97.

    >>> _iban_ok("GB82WEST12345698765432"), _iban_ok("GB82WEST12345698765433")
    (True, False)
    """
    digits = "".join(str(int(c, 36)) for c in compact[4:] + compact[:4])
    return int(digits) % 97 == 1


def _iban_end(m: re.Match[str]) -> int | None:
    """Where the IBAN starting ``m`` ends: words after it may be in the match."""
    ends = [m.end(), *(m.start() + s.start() for s in re.finditer(r"\s", m.group()))]
    for end in sorted(ends, reverse=True):
        compact = re.sub(r"\s", "", m.string[m.start() : end])
        if len(compact) >= _MIN_IBAN_LEN and _iban_ok(compact):
            return end
    return None


def _mask_ibans(text: str) -> str:
    out, pos = [], 0
    while m := _IBAN.search(text, pos):
        end = _iban_end(m)
        out += [text[pos : m.start()], "[iban]"] if end else [text[pos : m.start() + 4]]
        pos = end or m.start() + 4
    return "".join([*out, text[pos:]])


# ------------------------------------------------------------------------ card numbers

_SIRET_GROUPS = re.compile(r"\d{3} \d{3} \d{3} \d{5}")
_SIRET_BEFORE = re.compile(r"(?i)\bsiret\W{0,3}$")
_DINERS_PREFIX = re.compile(r"3[0689]")  # the only 14-digit cards


def _mask_card(m: re.Match[str]) -> str:
    number = m.group()
    digits = re.sub(r"\D", "", number)
    if not _luhn_ok(digits):
        return number
    company_id = len(digits) == 14 and (
        not _DINERS_PREFIX.match(digits)
        or _SIRET_GROUPS.fullmatch(number)
        or _SIRET_BEFORE.search(m.string[max(0, m.start() - 8) : m.start()])
    )
    return number if company_id else "[card]"


# -------------------------------------------------------------------------------- URLs

# Query keys that carry a login step as often as a filter: only a plain word is kept.
# So do keys that end in "key" or "sid" (accessKey, PHPSESSID).
_LOGIN_KEYS = frozenset("code state ticket key jwt nonce assertion otp".split())
_PLAIN_WORD = re.compile(r"[a-z]{1,12}|[A-Z]{1,12}|[A-Z][a-z]{1,11}")
_MAX_DEPTH = 3  # an address inside an address inside an address


def _decoded(raw: str) -> str:
    """``raw`` percent-decoded until it is stable (each pass makes it shorter)."""
    while (text := unquote(raw)) != raw:
        raw = text
    return raw


def _mask_piece(raw: str, depth: int) -> str:
    """One piece of a URL, unchanged unless something in it is masked."""
    text = _decoded(raw)
    if any(_is_opaque(part) for part in text.split("/")):
        return "[id]"
    masked = _mask(text, depth + 1)
    return raw if masked == text else quote(masked, safe="[]:/@")


def _mask_pair(pair: str, depth: int) -> str:
    raw_key, sep, raw_value = pair.partition("=")
    if not (sep and raw_value):
        return _mask_piece(raw_key, depth) + sep
    key = _decoded(raw_key)
    login = key.lower() in _LOGIN_KEYS or key.lower().endswith(("key", "sid"))
    secret = _is_secret_key(key) or (login and not _PLAIN_WORD.fullmatch(raw_value))
    value = REDACTED if secret else _mask_piece(raw_value.replace("+", " "), depth)
    if value == raw_value.replace("+", " "):
        value = raw_value
    return f"{_mask_piece(raw_key, depth)}={value}"


def _mask_segment(raw: str, depth: int) -> str:
    raw = raw.split(";", 1)[0]  # path parameters (;jsessionid=...)
    if raw.startswith("@"):
        return "[user]"
    if _is_opaque(_decoded(raw).replace("/", "")):  # a token holding an encoded slash
        return "[id]"
    return _mask_piece(raw, depth)


def _mask_url(url: str, depth: int = 0) -> str:
    """``url`` without credentials or fragment; secrets in its path and query masked.

    >>> _mask_url("https://u:pw@app.example/reset/9f8e7d6c5b4a3f2e?page=2#top")
    'https://app.example/reset/[id]?page=2'
    """
    if depth > _MAX_DEPTH:
        return REDACTED
    try:
        parts = urlsplit(url)
    except ValueError:
        return REDACTED
    netloc = parts.netloc.rpartition("@")[2]
    path = "/".join(_mask_segment(s, depth) for s in parts.path.split("/"))
    query = "&".join(_mask_pair(p, depth) for p in parts.query.split("&") if p)
    return urlunsplit((parts.scheme, netloc, path, query, ""))


# -------------------------------------------------------------------------------- text


def _mask(text: str, depth: int) -> str:
    text = _URL_IN_TEXT.sub(lambda m: _mask_url(m.group(), depth), text)
    text = _mask_ibans(text)
    for rule in _RULES:
        text = rule[0].sub(_NARROWER.get(rule, rule[1]), text)
    text = _NATIONAL_PHONE.sub("[phone]", text)
    return _CARD_CANDIDATE.sub(_mask_card, text)


def mask_prose(text: str) -> str:
    """``text`` with secrets and personal data masked, the rest kept as written.

    >>> mask_prose("Call 06 12 34 56 78 or pay GB82 WEST 1234 5698 7654 32 by Friday")
    'Call [phone] or pay [iban] by Friday'
    >>> mask_prose("Bearer abcdef123456 was refused, the token limit was not the cause")
    'Bearer [redacted] was refused, the token limit was not the cause'
    """
    return _mask(text, 0)
