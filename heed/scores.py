"""Feedback as score lines, for a monitoring loop to count.

A monitoring loop (measure, analyse, plan, execute) reads numbers with their ``n``,
not issue bodies. :func:`score_lines` turns stored reports into one flat JSON-ready
line each, in the shape of a human score on a trace (OpenInference's annotation:
``name``, ``label``, ``annotator_kind``; plus ``value`` and ``source``, the shape a
measure-and-improve loop counts), and the keys a loop joins and groups on (system,
version, session, tool). Free text never goes into a line: the report id points back
to it.

Which reports came from a conversation, and their kind, is read from what only the
server sets (the report's ``origin`` and labels), never from ``env.extra``, which a
widget client fills freely; the context fields are read only from those reports.

The caller and the session are pseudonymised with a keyed hash (HMAC-SHA256 under a
secret ``salt``, required: give it, or set ``HEED_SCORES_SALT``), so a loop can count
distinct people without holding who they are. That is pseudonymous, not anonymous,
data: whoever holds the key and a list of names can re-identify people, so keep the key
apart from the lines.

>>> from heed.base import Environment, Identity, Report
>>> r = Report(id="r1", title="[correction] Wrong count", identity=Identity(anon_id="a",
...     user="ana@example.org"), origin="mcp:demo",
...     labels=["feedback:correction", "via:assistant"],
...     env=Environment(extra={"feedback_kind": "correction", "server": "demo",
...                            "server_version": "1.0", "about_tool": "count"}))
>>> line = next(score_lines([r], salt="s"))
>>> line["name"], line["value"], line["source"], line["tool"], line["system"]
('user_feedback', -1, 'human', 'count', 'demo')
>>> "ana" in str(line)
False

From the command line, over a report directory::

    HEED_SCORES_SALT=... heed-feedback scores ~/.local/share/heed/feedback/my-connector
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
from collections.abc import Iterable, Iterator, Mapping

from heed.base import Report

SCORE_NAME = "user_feedback"
#: kind -> value; kept equal to ``heed.connector.KINDS`` (checked by a test).
KIND_VALUES: Mapping[str, int] = {
    "correction": -1,
    "problem": -1,
    "praise": 1,
    "idea": 0,
    "question": 0,
}


SALT_ENV = "HEED_SCORES_SALT"


def resolve_salt(salt: str | None = None) -> str:
    """The key for the hashes: ``salt``, else ``$HEED_SCORES_SALT``; never empty.

    >>> resolve_salt("k")
    'k'
    """
    salt = salt if salt else os.environ.get(SALT_ENV, "")
    if not salt:
        raise ValueError(
            f"score lines need a secret salt for the caller hash (salt=..., or "
            f"{SALT_ENV}): without one the hash of an e-mail is reversible by anyone "
            f"with a list of names"
        )
    return salt


def caller_key(caller: str | None, *, salt: str) -> str:
    """A short keyed hash of the caller (``""`` for none): countable, not readable.

    >>> caller_key("ana@x.org", salt="s") == caller_key("ANA@x.org", salt="s")
    True
    >>> caller_key(None, salt="s")
    ''
    """
    if not caller:
        return ""
    if not salt:
        raise ValueError("caller_key needs a non-empty salt")
    digest = hmac.new(salt.encode(), caller.strip().lower().encode(), hashlib.sha256)
    return digest.hexdigest()[:16]


ORIGIN_PREFIX = "mcp:"  # heed.connector's, repeated so this module stays light
ASSISTANT_LABEL = "via:assistant"
KIND_LABEL_PREFIX = "feedback:"


def from_assistant(report: Report) -> bool:
    """Whether :mod:`heed.connector` filed ``report`` (read from server-set fields)."""
    return report.origin.startswith(ORIGIN_PREFIX) and ASSISTANT_LABEL in report.labels


def _kind(report: Report) -> str:
    for label in report.labels:
        if label.startswith(KIND_LABEL_PREFIX):
            return label[len(KIND_LABEL_PREFIX) :]
    return ""


def score_line(report: Report, *, salt: str) -> dict:
    """One score line for ``report`` (see the module)."""
    trusted = from_assistant(report)
    extra = report.env.extra if trusted else {}
    kind = _kind(report) if trusted else ""
    rating = extra.get("rating", "")
    return {
        "ts": report.created_at.isoformat(),
        "report_id": report.id,
        "name": SCORE_NAME,
        "value": KIND_VALUES.get(kind),
        "label": kind or report.category.value,
        "rating": int(rating) if rating.isdigit() else None,
        "source": "human",
        "annotator_kind": "HUMAN",
        "capture": extra.get("capture", ""),
        "system": extra.get("server", ""),
        "version": extra.get("server_version", ""),
        "session": caller_key(extra.get("session"), salt=salt),
        "tool": extra.get("about_tool", ""),
        "consent": extra.get("consent", ""),
        "caller": caller_key(report.identity.user, salt=salt),
        "status": report.status.value,
    }


def score_lines(
    reports: Iterable[Report], *, salt: str | None = None, assistant_only: bool = True
) -> Iterator[dict]:
    """Score lines for ``reports``, oldest first.

    ``assistant_only`` keeps the reports filed from a conversation
    (:mod:`heed.connector`); turn it off to score widget reports too (their ``value``
    is ``None``: a widget report carries no polarity). ``salt``: see
    :func:`resolve_salt`.
    """
    salt = resolve_salt(salt)
    chosen = [r for r in reports if not assistant_only or from_assistant(r)]
    for report in sorted(chosen, key=lambda r: r.created_at):
        yield score_line(report, salt=salt)


def stored_reports(store: Mapping[str, str]) -> Iterator[Report]:
    """The reports in a report store (keys that do not parse are skipped)."""
    for key in store:
        try:
            yield Report.model_validate_json(store[key])
        except Exception:  # noqa: BLE001 - a stray file is not a report
            continue


def main(argv: list[str] | None = None) -> int:
    """``heed-feedback scores DIR [--salt-file F] [--all]``: score lines as JSON lines.

    The key comes from ``$HEED_SCORES_SALT`` or a file, never the command line (it
    would land in shell history and the process list).
    """
    from heed.storage import make_report_store

    parser = argparse.ArgumentParser(
        prog="heed-feedback scores",
        description="Print feedback reports as score lines (JSON lines) for a "
        "monitoring loop.",
    )
    parser.add_argument("rootdir", help="a report directory")
    parser.add_argument(
        "--salt-file", default=None, help=f"file holding the key (default ${SALT_ENV})"
    )
    parser.add_argument(
        "--all", action="store_true", help="also widget reports (value null)"
    )
    args = parser.parse_args(argv)
    store = make_report_store(args.rootdir)
    salt = None
    if args.salt_file:
        with open(args.salt_file, encoding="utf-8") as f:
            salt = f.read().strip()
    lines = score_lines(stored_reports(store), salt=salt, assistant_only=not args.all)
    for line in lines:
        sys.stdout.write(json.dumps(line, ensure_ascii=False) + "\n")
    return 0
