"""Masking for text a person reads before it is sent (the ``give_feedback`` preview).

:mod:`heed.redact` masks console and network capture, which nobody reads first, so its
rules are greedy. A note about a wrong answer is different: the person sees the exact
text and says yes, and the note is useless without the version, the record or the page
it is about. :func:`mask_prose` starts from the same rules and swaps the ones that
take ordinary words, record ids and version numbers for narrower ones. Secrets, e-mail
addresses, phone numbers and card numbers still go. Text that nobody reads first keeps
the rules of :mod:`heed.redact`.

It also masks IBANs and phone numbers written the national way with a leading 0
(``06 12 34 56 78``, ``030 1234567``); a number that starts otherwise is only masked in
its international form. Those two rules are here and not in ``redact.py`` because the
widget's recorder, which mirrors that file, has no room left in its size budget.

>>> mask_prose("In version 1.2.3.4 the basic plan of ana@example.com shows no author")
'In version 1.2.3.4 the basic plan of [email] shows no author'
>>> mask_prose("https://app.example/orders/4217?country=FR&token=abc123")
'https://app.example/orders/4217?country=FR&token=[redacted]'
"""

from __future__ import annotations

import base64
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

# ------------------------------------------------------------ references and tokens

_UUID = re.compile(r"(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# A reference's pieces: a word, a number, both ("LEGIARTI000006", "12345v2", "24T10"),
# or short ("q3b")
_REFERENCE_PIECE = re.compile(r"[^\W\d_]*\d*(?:[vT]\d+)?|.{1,3}")


_MIN_LETTER_KEY = 30  # letters in a row, more than a long word has


def _has_digit(text: str) -> bool:
    return any(c.isdigit() for c in text)


def _has_letter(text: str) -> bool:
    return any(c.isalpha() for c in text)


def _reads_as_reference(run: str) -> bool:
    """Whether ``run`` is a number, a UUID, or words and numbers joined by separators.

    >>> [_reads_as_reference(s) for s in ("4217", "INV-2026-000123", "report-q3-2026")]
    [True, True, True]
    >>> _reads_as_reference("9f8e7d6c5b4a3f2e")
    False
    """
    return bool(_UUID.fullmatch(run)) or all(
        _REFERENCE_PIECE.fullmatch(piece) for piece in re.split(r"[-_.]", run)
    )


def _is_opaque(text: str) -> bool:
    """Whether a piece of a URL is a token: as in a request URL, references aside.

    >>> [_is_opaque(s) for s in ("9f8e7d6c5b4a3f2e", "AbCdEfGhIjKlMnOpQrSt")]
    [True, True]
    >>> [_is_opaque(s) for s in ("4217", "INV-2026-000123", "settings")]
    [False, False, False]
    """
    if _has_digit(text) and _reads_as_reference(text):
        return False
    return _looks_like_token(text) or any(  # "hf_" and a long run of letters
        len(piece) >= _MIN_LETTER_KEY
        and not _has_digit(piece)
        and _looks_like_token(piece)
        for piece in re.split(r"[-_]", text)
    )


_WORDY = re.compile(
    r"[^\W\d_]{5,}"
)  # what a slug has and a grouped licence key has not


def _mask_long_run(m: re.Match[str]) -> str:
    run = m.group()
    slug = _WORDY.search(run) and _reads_as_reference(run)
    keep = slug or _UUID.fullmatch(run) or not (_has_digit(run) and _has_letter(run))
    return run if keep else "[id]"


# --------------------------------------------------------------- keys and credentials

# Ordinary words that hold a sensitive one ("auth", "secret").
_ORDINARY_WORD = re.compile(
    r"(?i)author(?:s|ed|ity|ities)?(?!i[sz])|authentic(?:ated|ity)?(?!at)"
    r"|secretar(?:y|ies|iat)"
)
_TOKEN_COUNT = re.compile(r"(?i)(?:\w*[_-])?tokens|token[_-]?(?:count|limit|usage)")
_COUNT = re.compile(r"\d{1,7}\.?")


def _is_secret_key(key: str) -> bool:
    """Whether the value of ``key`` is a secret, in a sentence as in a setting.

    >>> [_is_secret_key(k) for k in ("token", "authToken", "GITHUB_TOKEN2", "password")]
    [True, True, True, True]
    >>> [_is_secret_key(k) for k in ("author", "authority", "secretary", "page")]
    [False, False, False, False]
    """
    return _is_sensitive_key(_ORDINARY_WORD.sub("", key))


_mask_secret_value = _secret_value(REDACTED, is_secret=_is_secret_key)


def _mask_key_value(m: re.Match[str]) -> str:
    if _TOKEN_COUNT.fullmatch(m.group(1)) and _COUNT.fullmatch(m.group(3)):
        return m.group()  # "tokens: 1200"
    return _mask_secret_value(m)


def _is_basic_credential(value: str) -> bool:
    """Whether ``value`` is base64 for ``user:password``."""
    try:
        text = base64.b64decode(value + "=" * (-len(value) % 4), validate=True).decode()
    except ValueError:
        return False
    return ":" in text and text.isprintable()


# "token 4839", "token 483 920": a one-time code in a sentence, not a count ("max token
# 4096", "token 128 000"). Goes last, when longer numbers and keys are masked already.
_SHORT_CODE = re.compile(
    r"(?i)(?<!max[ _-])\b(bearer|token)(\s+)"
    r"(?:\d{4,5}|\d{3}[ \u00a0\u202f](?!000)\d{3})"
    r"(?!\w|[ \u00a0\u202f./-]\d| of \d)"
)


def _is_credential(scheme: str, value: str) -> bool:
    """Whether what follows an authorization ``scheme`` is a key, not the next word.

    >>> [_is_credential("Bearer", s) for s in ("abc123", "qwertyuiop", "token")]
    [True, True, False]
    >>> [_is_credential("basic", s) for s in ("YTpi", "plan", "B2B", "JavaScript")]
    [True, False, False, False]
    """
    if value.endswith("=") or _UUID.fullmatch(value) or _is_opaque(value):
        return True
    if _has_digit(value):
        if scheme.lower() in ("bearer", "token"):
            return _has_letter(value) or len(value) >= 6
        return len(value) >= 8 and not _reads_as_reference(value)
    if scheme in ("Bearer", "BEARER"):  # as in a header, not "the bearer presents it"
        return len(value) >= 7 and not value.lower().startswith(("auth", "token"))
    return scheme.lower() == "basic" and _is_basic_credential(value)


def _mask_after_scheme(m: re.Match[str]) -> str:
    scheme, space = m.group(1), m.group(2)
    value = m.group()[len(scheme + space) :].rstrip(".")
    return f"{scheme}{space}{REDACTED}" if _is_credential(scheme, value) else m.group()


# ------------------------------------------------------------------- version numbers

# "version 1.2.3.4", "v1.2.3.4", "/releases/1.2.3.4"
_VERSION_WORD = r"versions?|ver|releases?|build|firmware|chrome|section"
_VERSION_NAME = rf"(?i)\b(?:{_VERSION_WORD})\.?(?: (?:is|was|number))?[ :=/]*"
_VERSION_BEFORE = re.compile(rf"{_VERSION_NAME}v?$|\bv\.? ?$")
# "version 1.2.3 to 1.2.3.4": groups 1 and 2 are the version before, 1 its first number
_VERSIONS_BEFORE = re.compile(
    rf"{_VERSION_NAME}(?:v?(\d+)((?:\.\d+){{1,3}}),? "
    r"(?:(?:to|and|or|than|et|ou|à|und|oder|bis) )?)+v?$"
)
_PRIVATE_ADDRESS = re.compile(r"10\.|127\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.")
_VERSION_WINDOW = 48  # characters before a dotted number that may name it a version


def _is_version(number: str, before: str) -> bool:
    """Whether the text ``before`` a dotted ``number`` makes it a version.

    After another version, it is one when their first numbers are close, and closer
    when the other has fewer parts: it says less about what comes next.

    >>> _is_version("1.2.3.4", "in version "), _is_version("1.2.3.4", "from ")
    (True, False)
    >>> [_is_version(n, "version 1.2.3 and ") for n in ("2.0.0.1", "192.0.2.20")]
    [True, False]
    """
    if _VERSION_BEFORE.search(before):
        return True
    other = _VERSIONS_BEFORE.search(before)
    if not other:
        return False
    gap = abs(int(number.split(".")[0]) - int(other.group(1)))
    if other.group(2).count(".") == 3:
        return gap <= 2
    return gap <= 1 and not _PRIVATE_ADDRESS.match(number)


def _mask_ipv4(m: re.Match[str]) -> str:
    before = m.string[max(0, m.start() - _VERSION_WINDOW) : m.start()]
    is_address = all(int(part) <= 255 for part in m.group().split("."))
    return "[ip]" if is_address and not _is_version(m.group(), before) else m.group()


_NARROWER: dict[_Rule, _Replacement] = {
    _SCHEME_RULE: _mask_after_scheme,
    _KEY_VALUE_RULE: _mask_key_value,
    _LONG_RUN_RULE: _mask_long_run,
    _IPV4_RULE: _mask_ipv4,
}

# ------------------------------------------------------- phone numbers with a leading 0

_GAP = r"[ \u00a0\u202f./-]"
_HOURS = r"[0-2]?\d\.[0-5]\d-[0-2]?\d\.[0-5]\d"  # 08.30-12.30
_ZERO_NUMBER = r"0(?:[ \u00a0\u202f()/.-]{0,3}\d){8}"
_NATIONAL_PHONE = re.compile(
    r"(?<![\w.+-])(?:"
    rf"0[1-9]({_GAP}?)\d\d(?:\1\d\d){{3}}"  # 06 12 34 56 78, 0612345678
    r"|0[1-9]\d{9}"  # 07700900123
    # the others: not in the middle of a longer number (but for opening hours), no date,
    rf"|(?:(?<!\d[ /])|(?<=-\d\d\.\d\d[ /])(?!0{_HOURS}))"
    rf"(?!0\d{_GAP}\d\d?{_GAP}(?:19|20)\d\d(?!\d))"
    # not opening hours, alone or before others or before a whole phone number
    rf"(?!0{_HOURS}(?![.-]?\d|[ \u00a0\u202f/](?!{_HOURS}(?!\d)|{_ZERO_NUMBER})\d))"
    r"(?=(?:[ \u00a0\u202f()/.-]{0,3}\d){9})(?:"  # and at least nine digits
    r"00[1-9]\d{0,2}[ .-][\d ().-]{6,16}\d"  # 0033 6 12 34 56 78
    # 030 1234567, (030) 123 45 67, 06-12345678, 0470/12.34.56, 020 7946 0958
    rf"|\(?0[1-9]\d{{0,4}}\)?(?: ?[/-] ?|{_GAP})\d{{2,8}}(?:{_GAP}\d{{2,4}}){{0,3}}"
    r"))(?!\w)",
    re.ASCII,
)
_REFERENCE_BEFORE = re.compile(
    r"(?i)\b(?:invoice|order|ticket|lot|isbn(?:-1[03])?|siren|siret|commande|facture"
    r"|rechnung|konto|(?:kunden|bestell|rechnungs)nummer)"
    r"(?: (?:number|no|n°|numéro|(?P<abbreviated>nr|id)))?\W{0,3}$"
)
_REFERENCE_WINDOW = 24  # characters before a number that may name it a reference


def _mask_phone(m: re.Match[str]) -> str:
    before = m.string[max(0, m.start() - _REFERENCE_WINDOW) : m.start()]
    reference = _REFERENCE_BEFORE.search(before)
    # "order id 0123456789", but not "order id: 06 12 34 56 78"
    keep = reference and (m.group().isdigit() or not reference["abbreviated"])
    return m.group() if keep else "[phone]"


# ------------------------------------------------------------------------------- IBANs

_IBAN = re.compile(
    r"(?:(?<![A-Za-z0-9_-])|(?<=IBAN))(?![0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-)"  # not a UUID
    r"(?:[A-Za-z]{2}|[A-Z]{2} )[0-9]{2}"
    r"(?:[ .\t\u00a0\u2009\u202f-]{0,2}[A-Za-z0-9]){11,30}(?![A-Za-z0-9])"
)
_MIN_IBAN_LEN, _MIN_IBAN_DIGITS = 15, 10


def _iban_ok(compact: str) -> bool:
    """The IBAN check: the number, rearranged, is 1 modulo 97.

    >>> _iban_ok("GB82WEST12345698765432"), _iban_ok("GB82WEST12345698765433")
    (True, False)
    """
    if len(compact) < _MIN_IBAN_LEN or len(re.findall(r"\d", compact)) < (
        _MIN_IBAN_DIGITS
    ):
        return False
    digits = "".join(str(int(c, 36)) for c in compact[4:] + compact[:4])
    return int(digits) % 97 == 1


def _iban_end(m: re.Match[str]) -> int | None:
    """Where the IBAN starting ``m`` ends: words after it may be in the match."""
    gaps = re.finditer(r"[^A-Za-z0-9]+", m.group())
    for end in [m.end(), *reversed([m.start() + gap.start() for gap in gaps])]:
        if _iban_ok(re.sub(r"[^A-Za-z0-9]", "", m.string[m.start() : end])):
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

_PASSWORD_KEY = re.compile(
    r"(?:.*_)?(?:pw|mdp|(?:user)?pass|pass_?(?:code|phrase|key)|pin_?code"
    r"|mot_?de_?passe|kennwort|contrase[nñ]a)"
    r"(?:_?\d+)?(?:_(?:confirm(?:ation)?|repeat|again))?"
)
# Query keys that carry a login step as often as a filter: only a plain word is kept.
_LOGIN_KEY = re.compile(
    r"(?:.*_)?(?:state|ticket|(?:app|access|licen[cs]e)?key|jwt|nonce|assertion|t?otp"
    r"|2fa|magic|hmac|sig|sess|[a-z]*sid)"
    r"|invite|invitation|reset|confirm|confirmation|verify|activate|activation"
    r"|(?:(?:verification|confirmation|activation|security|user|device|access|login"
    r"|reset|invite|confirm|t?otp|2fa|mfa|sms|email|one_time|oob)_)?code"
    r"(?:_verifier|_challenge)?"
)
_PLAIN_WORD = re.compile(r"\d|[a-z]{1,8}|[A-Z]{1,3}|[A-Z][a-z]{1,11}")
# Words in a path that make what follows a key: the link itself lets its holder in.
_LOGIN_PATH = re.compile(
    r"(?i)(?:^|[_-])(?:reset|verify|verification|confirm|confirmation|activate"
    r"|activation|invites?|invitations?|magic|login|signin|signup|join|share|shared"
    r"|unsubscribe|(?:web)?hooks?|tokens?|auth|oauth2?|sso|callback)(?:$|[_-])"
)
_URL_RUN = re.compile(r"[A-Za-z0-9_.~-]+")
_PADDED_BASE64 = re.compile(r"[A-Za-z0-9+ /_-]{8,}={1,2}")  # a "+" may read as " "
_IS_ADDRESS = re.compile(
    r"/|[^?\s]*\?[^=\s]*="
)  # "/cb?code=1": an address on this site
_MAX_DEPTH = 3  # an address inside an address inside an address


def _decoded(raw: str) -> str:
    """``raw`` percent-decoded until it is stable (each pass makes it shorter)."""
    while (text := unquote(raw)) != raw:
        raw = text
    return raw


def _mask_piece(
    raw: str, depth: int, *, before: str = "", is_value: bool = False
) -> str:
    """One piece of a URL, unchanged unless something in it is masked.

    ``before`` is a word just before it that may name it a version; a query value
    (``is_value``) may be an address itself.
    """
    text = _decoded(raw)
    if _PADDED_BASE64.fullmatch(text):
        return "[id]"
    if is_value and _IS_ADDRESS.match(text):
        masked = _mask_url(text, depth + 1)
    else:
        masked = _URL_RUN.sub(
            lambda m: "[id]" if _is_opaque(m.group()) else m.group(), text
        )
    before = f"{before} " if re.fullmatch(_VERSION_WORD, before, re.I) else ""
    masked = _mask(before + masked, depth + 1)[len(before) :]
    return raw if masked == text else quote(masked, safe="[]:/@?=", errors="replace")


def _holds_a_key(key: str, value: str) -> bool:
    """Whether the query parameter ``key=value`` lets its reader in."""
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    name = re.sub(r"[\W_]+", "_", words).strip("_").lower()
    return (
        any(_is_secret_key(part) for part in re.findall(r"[\w-]+", key))
        or bool(_PASSWORD_KEY.fullmatch(name))
        or bool(_LOGIN_KEY.fullmatch(name) and not _PLAIN_WORD.fullmatch(value))
    )


def _mask_pair(pair: str, depth: int, *, login: bool) -> str:
    raw_key, sep, raw_value = pair.partition("=")
    if not (sep and raw_value):
        return _mask_piece(raw_key, depth) + sep
    key = _decoded(raw_key)
    value = raw_value.replace("+", " ")
    if _holds_a_key(key, value) or (login and _has_digit(value)):
        masked = REDACTED
    else:
        masked = _mask_piece(value, depth, before=key, is_value=True)
    return f"{_mask_piece(raw_key, depth)}={raw_value if masked == value else masked}"


def _mask_path(path: str, depth: int) -> tuple[str, bool]:
    """``path`` masked, and whether a word in it makes the rest of the URL a key."""
    out, login, before = [], False, ""
    for raw in path.split("/"):
        raw = raw.split(";", 1)[0]  # path parameters (;jsessionid=...)
        text = _decoded(raw)
        if re.match(r"@[^\W\d]", text):  # a handle, not a place on a map
            out.append("[user]")
        elif (login and _has_digit(text)) or _is_opaque(text.replace("/", "")):
            out.append("[id]")  # the second: a token may hold an encoded slash
        else:
            out.append(_mask_piece(raw, depth, before=before))
        login = login or bool(_LOGIN_PATH.search(text))
        before = text
    return "/".join(out), login


def _mask_url(url: str, depth: int = 0) -> str:
    """``url`` without its credentials; secrets in its path, query and fragment masked.

    >>> _mask_url("https://u:pw@app.example/files/9f8e7d6c5b4a3f2e?page=2#top")
    'https://app.example/files/[id]?page=2#top'
    >>> _mask_url("https://app.example/reset/123e4567-e89b-42d3-a456-426614174000")
    'https://app.example/reset/[id]'
    """
    if depth > _MAX_DEPTH:
        return REDACTED
    try:
        parts = urlsplit(url)
    except ValueError:
        return REDACTED
    path, login = _mask_path(parts.path, depth)
    query = "&".join(
        _mask_pair(p, depth, login=login) for p in parts.query.split("&") if p
    )
    fragment = parts.fragment
    if "=" in fragment and "?" not in fragment:  # "#access_token=..."
        fragment = _mask_url(f"?{fragment}", depth + 1).removeprefix("?")
    elif fragment:  # "#top", "#/orders/4217?page=2"
        fragment = _mask_url(fragment, depth + 1)
    netloc = parts.netloc.rpartition("@")[2]
    return urlunsplit((parts.scheme, netloc, path, query, fragment))


def _mask_url_in_text(url: str, depth: int) -> str:
    bare = url.rstrip("?;.,!:")  # the sentence's own
    return _mask_url(bare, depth) + url[len(bare) :]


# -------------------------------------------------------------------------------- text


def _mask(text: str, depth: int) -> str:
    text = _URL_IN_TEXT.sub(lambda m: _mask_url_in_text(m.group(), depth), text)
    text = _mask_ibans(text)
    for rule in _RULES:
        text = rule[0].sub(_NARROWER.get(rule, rule[1]), text)
    text = _NATIONAL_PHONE.sub(_mask_phone, text)
    text = _CARD_CANDIDATE.sub(_mask_card, text)
    return _SHORT_CODE.sub(rf"\1\2{REDACTED}", text)


def mask_prose(text: str) -> str:
    """``text`` with secrets and personal data masked, the rest kept as written.

    >>> mask_prose("Call 06 12 34 56 78 or pay GB82 WEST 1234 5698 7654 32 by Friday")
    'Call [phone] or pay [iban] by Friday'
    >>> mask_prose("Bearer abcdef123456 was refused, the token limit was not the cause")
    'Bearer [redacted] was refused, the token limit was not the cause'
    """
    return _mask(text, 0)
