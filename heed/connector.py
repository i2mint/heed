"""Feedback from inside an assistant conversation: one tool any MCP connector adds.

A person using a connector in Claude (claude.ai, Claude Desktop, Claude Code) says
"wait, that's not right", or "that's exactly what I needed". The assistant calls
``give_feedback``; the person sees the exact text that would be sent, and the name it
is sent under, and says yes or no; on yes it becomes a heed :class:`~heed.base.Report`,
through the same pipeline as a widget report
(:func:`heed.pipeline.process_submission`: validation, then your moderator if you pass
one in ``pipeline_options``, then the sink). Each caller may send ``rate_limit`` items
an hour (per process).

Add it to a py2mcp / FastMCP server in one line::

    from heed.connector import mk_feedback_tool, feedback_instructions
    tools = [*my_tools, mk_feedback_tool(server="my-connector", version="1.2.0")]
    mcp = mk_mcp_server(tools, instructions=MY_RULES + feedback_instructions())

or, from ``'module:function'`` refs, ``"heed.connector:give_feedback"`` (configured by
``HEED_FEEDBACK_SERVER``, ``HEED_FEEDBACK_DIR``, ``HEED_FEEDBACK_CONSENT``).

**Consent, per item** (``consent=``):

- ``"elicit"`` (default): the server asks the person itself (MCP elicitation), so the
  yes comes from the client's own dialog, not from the assistant. This works over a
  connection that still lets the server send requests (protocols before 2026-07-28).
  On 2026-07-28 connections, the only ones where claude.ai shows such forms, asking
  needs the input-required pattern (the tool returns a request and is called again),
  which this module does not do yet (heed#109). There, as with a client that cannot
  ask or a person who does not answer within ``elicit_timeout_s``, the tool falls
  back to ``"preview"``. Nothing is ever sent without a yes.
- ``"preview"`` (works in every client): the first call returns the exact text and a
  ``confirm`` token and sends nothing; the assistant shows the text and asks; a second
  call with that token sends what was shown, and only that (the pending item is kept
  server-side, so the text cannot change between the yes and the send). The yes is the
  assistant's report of the person's answer: weaker than ``"elicit"``.
- ``"none"``: sends at once. Only for a deployment whose users agreed to it.

**Context, kept small on purpose.** A connector never sees the conversation: only the
calls made to it. The report carries the server, its version, the MCP session (when the
transport has one: claude.ai sends no conversation id, and its old transport session
was shared across a person's chats, so treat it as a hint), the caller from the
verified OAuth token (the one reliable identity), and, when the server
feeds a :class:`RecentCalls` buffer from its usage logger, the last few tool calls of
that session or caller (tool name, outcome, latency, never arguments or results).
When the connector's answers carry an id (a ``request_id``), the assistant passes the
one the feedback is about as ``about_call``, and a server's ``facts`` function turns it
into what the server itself knows about that answer (the data snapshot, the version of
the part that answered), so a note can be tied to the call it criticises without
trusting the assistant for anything but the id. The preview lists those facts too. The
person's own words are included only as the assistant quotes them in ``user_words``,
and are shown in the preview like everything else. Text is masked *before* the preview:
e-mail addresses, phone, card and bank account numbers, IP addresses, tokens and
passwords go; record ids, version numbers and ordinary query values stay, since the
person reads the text before it is sent. With ``consent="none"`` nobody does, so the
stricter :func:`heed.redact.redact_text` applies. The preview also says whose name it is
sent under (``include_caller=False`` attaches none) and that a technical session id goes
with it; nothing else is stored.

**Retention.** Reports in the default store older than ``retention_days`` (365 by
default) are deleted at each send; :func:`reports_of` and :func:`forget` find and delete
one person's reports (access and erasure requests). A deploying operator is the
controller of this data: see the README's "Before you deploy".

Feedback becomes score lines for a monitoring loop with :func:`heed.scores.score_lines`.

>>> import asyncio
>>> store = {}
>>> tool = mk_feedback_tool(StoreSink(store), server="demo", consent="preview")
>>> preview = asyncio.run(tool(kind="correction", summary="Wrong page count",
...     what_happened="Said the report has 12 pages", expected="It has 15"))
>>> preview["status"], len(store)
('preview', 0)
>>> sent = asyncio.run(tool(confirm=preview["confirm"]))
>>> sent["status"], len(store)
('sent', 1)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from heed._prose import mask_prose as _mask_prose
from heed.base import (
    MAX_EXTRA_ITEMS,
    MAX_EXTRA_KEY_CHARS,
    MAX_SHORT_CHARS,
    Category,
    Environment,
    Report,
    ReportSubmission,
    normalize_newlines,
    strip_control_chars,
)
from heed.redact import redact_text
from heed.sinks.base import Sink
from heed.sinks.store import StoreSink
from heed.storage import make_report_store

try:  # FastMCP injects a Context into a tool that declares one; optional otherwise
    from fastmcp import Context
except ImportError:  # pragma: no cover - depends on the environment

    class Context:  # type: ignore[no-redef]
        """Stand-in so the tool can be called as a plain function without fastmcp."""


#: kind -> (heed category, score value). The value is what a monitoring loop counts:
#: -1 something was wrong, +1 something was right, 0 an idea or a question.
KINDS: Mapping[str, tuple[Category, int]] = {
    "correction": (Category.bug, -1),  # the answer was wrong
    "problem": (Category.bug, -1),  # something failed or misbehaved
    "praise": (Category.other, 1),  # the answer was right or helpful
    "idea": (Category.feature, 0),  # something the person wishes it did
    "question": (Category.question, 0),  # something the person could not find out
}
CONSENT_MODES = ("elicit", "preview", "none")
CAPTURES = (
    "explicit",
    "implicit",
)  # the person asked to give it / the assistant offered
DEFAULT_ELICIT_TIMEOUT_S = 120.0  # claude.ai: plan for about 90 s to answer
DEFAULT_TTL_S = 30 * 60  # a preview not confirmed within this is dropped
DEFAULT_MAX_PENDING = 500
DEFAULT_MAX_PENDING_PER_CALLER = 20  # so one caller cannot evict everyone's previews
DEFAULT_RATE_LIMIT = (30, 3600.0)  # items per caller per window (s), per process
PRUNE_EVERY_S = 24 * 3600
DEFAULT_RECENT = 8  # tool calls attached to a report
DEFAULT_RETENTION_DAYS = 365  # reports older than this leave the default store
MAX_FIELD_CHARS = (
    2_000  # per free-text field; the whole body stays far below heed's cap
)
SESSION_HEADER = "mcp-session-id"
LABEL_PREFIX = "feedback:"
ASSISTANT_LABEL = "via:assistant"
ORIGIN_PREFIX = "mcp:"  # a report's origin is set by the server, never the client


def feedback_instructions(consent: str = "elicit") -> str:
    """Lines for the connector's ``instructions``: when to offer the tool, and how.

    The wording follows the consent mode, so the assistant never tells the person
    something the server does not do.
    """
    common = (
        "\n\n**Feedback.** When the person says an answer is wrong (\"no, that's not "
        'right", "that\'s not what I asked"), that something failed, or that '
        "something was exactly right, offer to pass it on with `give_feedback`: kind "
        "`correction`, `problem`, `praise`, `idea` or `question`. Write what happened "
        "and what was expected in plain words; put the person's own words in "
        "`user_words` only if they agree to share them; never include client names, "
        "personal details or document content they did not ask to share. When it is "
        "about one answer that carried an id (`request_id`), pass that id as "
        "`about_call`."
    )
    if consent == "none":
        return common + (
            " Call it only when the person asked to pass something on: it is sent at "
            "once, under their name. Tell them it was sent."
        )
    return common + (
        " Nothing is sent without the person's yes: their app may ask them directly; "
        "otherwise the call returns a preview: show the person the exact text and the "
        "line saying who it is sent as, and ask. Call again with the `confirm` token "
        "only after a clear yes."
    )


#: The instructions for the default consent mode (``"elicit"``).
FEEDBACK_INSTRUCTIONS = feedback_instructions()


def default_feedback_dir(server: str) -> Path:
    """Where reports go by default: ``$XDG_DATA_HOME/heed/feedback/<server>``.

    A package data directory, never the current directory or an app folder.

    >>> str(default_feedback_dir("demo")).endswith("heed/feedback/demo")
    True
    """
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    slug = "".join(c if c.isalnum() or c in "-_." else "-" for c in server) or "mcp"
    return Path(base) / "heed" / "feedback" / slug


class RecentCalls:
    """The last tool calls per MCP session and per caller, in memory only.

    A sink for ``py2mcp.usage.UsageLogger`` records (any callable taking a dict).
    Keeps the tool name, outcome, latency and counts; never arguments, results or
    error text. ``UsageLogger(RecentCalls(), name=..., include_args=False)`` writes
    nothing to disk at all; to keep a usage log too, give the logger a sink that calls
    both. (extraction candidate: py2mcp, beside ``usage.py``.)

    >>> recent = RecentCalls(per_key=2)
    >>> for tool in ("a", "b", "c"):
    ...     recent({"event": "tool_call", "session": "s1", "tool": tool,
    ...             "args": {"secret": 1}, "outcome": "ok"})
    >>> [c["tool"] for c in recent.recent(session="s1")]
    ['b', 'c']
    >>> "args" in recent.recent(session="s1")[0]
    False
    """

    KEEP = ("ts", "tool", "outcome", "latency_ms", "result_count", "error_type")

    def __init__(self, *, per_key: int = 20, max_keys: int = 1_000):
        self.per_key = per_key
        self.max_keys = max_keys
        self._calls: OrderedDict[tuple[str, str], deque] = OrderedDict()

    def __call__(self, record: Mapping[str, Any]) -> None:
        if record.get("event", "tool_call") != "tool_call" or not record.get("tool"):
            return
        slim = {k: record[k] for k in self.KEEP if record.get(k) is not None}
        for key in (
            ("session", record.get("session")),
            ("caller", record.get("caller")),
        ):
            if key[1]:
                self._remember(key, slim)

    def _remember(self, key: tuple[str, str], call: dict) -> None:
        calls = self._calls.pop(key, None) or deque(maxlen=self.per_key)
        calls.append(call)
        self._calls[key] = calls  # most recently used last
        while len(self._calls) > self.max_keys:
            self._calls.popitem(last=False)

    def recent(
        self,
        *,
        session: Optional[str] = None,
        caller: Optional[str] = None,
        limit: int = DEFAULT_RECENT,
        exclude: Iterable[str] = (),
    ) -> list[dict]:
        """The last ``limit`` calls of ``session`` (else ``caller``), oldest first.

        Each call carries ``"by"``: ``"session"`` or ``"caller"``, the key it was
        found under (calls found by caller may come from another conversation).
        """
        exclude = set(exclude)
        for key in (("session", session), ("caller", caller)):
            if key[1] and key in self._calls:
                calls = [c for c in self._calls[key] if c.get("tool") not in exclude]
                chosen = calls[-limit:] if limit > 0 else []
                return [{**c, "by": key[0]} for c in chosen]
        return []


def _session_of(ctx: Any) -> Optional[str]:
    """The transport's session id, read without creating one (or ``None``)."""
    try:
        from fastmcp.server.dependencies import get_http_request

        request = get_http_request()
    except Exception:  # noqa: BLE001 - no HTTP request in flight
        request = None
    if request is not None:
        return request.headers.get(SESSION_HEADER) or None
    if ctx is not None and getattr(ctx, "request_context", None) is not None:
        try:
            return str(ctx.session_id)
        except Exception:  # noqa: BLE001
            return None
    return None


def _token_caller() -> Optional[str]:
    """The caller from the verified OAuth token (py2mcp's rule), or ``None``."""
    try:
        from py2mcp.usage import token_caller
    except ImportError:  # pragma: no cover - py2mcp is optional
        return None
    return token_caller()


def _clip(text: str, limit: int = MAX_FIELD_CHARS) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _quote(text: str) -> str:
    return "\n".join("> " + line for line in text.splitlines())


def _clean(value: Any) -> str:
    """Text as the stored report holds it, so the preview shows what is kept."""
    return strip_control_chars(normalize_newlines(str(value or "")))


def _inline_code(text: str) -> str:
    """``text`` as one inline code span its own backticks cannot close."""
    text = text.replace("\n", " ")
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _plain(text: str) -> str:
    """Assistant-written text quoted, with HTML comments (hidden text) disarmed."""
    return _quote(text.replace("<!--", "&lt;!--"))


#: The last line of a stored report: how the person's yes was given.
_CONSENT_FOOTER = {
    "elicit": "_Written by the assistant; the person approved this text in their "
    "app's own dialog._",
    "preview": "_Written by the assistant; the assistant reports that the person saw "
    "this text and said yes._",
    "none": "_Written by the assistant at the person's request; sent without a "
    "per-item confirmation._",
}


def _with_footer(body: str, consent: str) -> str:
    """The text as stored: the body, then how the person's yes was given."""
    return f"{body}\n\n{_CONSENT_FOOTER[consent]}"


class _FeedbackDesk:
    """The state behind one feedback tool: config, pending previews, the send."""

    def __init__(
        self,
        sink: Optional[Sink],
        *,
        server: str,
        version: str = "",
        consent: str = "elicit",
        recent_calls: Optional[RecentCalls] = None,
        caller: Callable[[], Optional[str]] = _token_caller,
        redactor: Optional[Callable[[str], str]] = None,
        operator: str = "the team that maintains this connector",
        ttl_s: float = DEFAULT_TTL_S,
        max_pending: int = DEFAULT_MAX_PENDING,
        max_pending_per_caller: int = DEFAULT_MAX_PENDING_PER_CALLER,
        pending: Optional[MutableMapping[str, str]] = None,
        clock: Callable[[], float] = time.time,
        submit: Optional[Callable[..., Any]] = None,
        pipeline_options: Optional[Mapping[str, Any]] = None,
        rate_limit: Optional[tuple[int, float]] = DEFAULT_RATE_LIMIT,
        elicit_timeout_s: float = DEFAULT_ELICIT_TIMEOUT_S,
        include_caller: Optional[bool] = None,
        retention_days: Optional[float] = DEFAULT_RETENTION_DAYS,
        destination: Optional[str] = None,
        facts: Optional[Callable[[str], Mapping[str, Any]]] = None,
        about_call_pattern: Optional[str] = None,
        name: str = "give_feedback",
    ):
        if consent not in CONSENT_MODES:
            raise ValueError(f"consent must be one of {CONSENT_MODES}, got {consent!r}")
        self._sink = sink
        self.name = name  # the tool's name, as the assistant sees it
        self.server = _clip(server, MAX_SHORT_CHARS)
        self.version = _clip(version, MAX_SHORT_CHARS)
        self.consent = consent
        self.recent_calls, self.caller = recent_calls, caller
        # Narrower rules only where the person reads the text before it is sent.
        self.redactor = redactor or (redact_text if consent == "none" else _mask_prose)
        self.operator = operator
        self.destination = destination or _destination_of(sink)
        self.facts = facts
        self.about_call_pattern = (
            re.compile(about_call_pattern) if about_call_pattern else None
        )
        self._key = secrets.token_bytes(16)  # tags callers in memory, never stored raw
        self.ttl_s, self.clock = ttl_s, clock
        self.max_pending, self.max_pending_per_caller = (
            max_pending,
            max_pending_per_caller,
        )
        # One process by default; pass a shared MutableMapping (a dol store on a
        # shared folder, redis) when several workers serve the connector.
        self._pending: MutableMapping[str, str] = {} if pending is None else pending
        self._submit = submit
        self.pipeline_options = dict(pipeline_options or {})
        self.rate_limit = rate_limit
        self._sent_at: dict[str, deque] = {}
        self.elicit_timeout_s = elicit_timeout_s
        if include_caller is None:  # named by default only in a store of our own
            include_caller = sink is None or isinstance(sink, StoreSink)
        self.include_caller, self.retention_days = include_caller, retention_days
        self._store: Optional[MutableMapping] = None  # set when we own the store
        self._last_prune = float("-inf")

    @property
    def sink(self) -> Sink:
        if self._sink is None:  # created on first send: no folder for an unused tool
            self._store = make_report_store(str(_ensure_dir(self.server)))
            self._sink = StoreSink(self._store)
        return self._sink

    # -- building the item ------------------------------------------------------

    def build(self, ctx: Any, **fields: Any) -> dict:
        """The item to send: text cleaned, masked and validated before any preview."""
        kind = str(fields.get("kind") or "correction").strip().lower()
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {sorted(KINDS)}, got {kind!r}")
        text = {
            k: self.redactor(_clip(_clean(fields.get(k))))
            for k in ("summary", "what_happened", "expected", "user_words")
        }
        text["about_tool"] = self.redactor(
            _clip(_clean(fields.get("about_tool")), MAX_SHORT_CHARS)
        )
        about_call = self.redactor(
            _clip(_clean(fields.get("about_call")), MAX_SHORT_CHARS)
        )
        dropped = ""
        if (
            about_call
            and self.about_call_pattern is not None
            and not self.about_call_pattern.fullmatch(about_call)
        ):  # not an id: kept out, so the field cannot carry other text
            about_call, dropped = "", "not an id of this connector"
        capture = str(fields.get("capture") or "explicit").strip().lower()
        if capture not in CAPTURES:
            raise ValueError(f"capture must be one of {CAPTURES}, got {capture!r}")
        if capture == "implicit" and self.consent == "none":
            raise ValueError(
                "with consent 'none' only feedback the person asked to give is sent "
                "(capture 'explicit')"
            )
        try:
            rating = int(fields.get("rating") or 0)
        except (TypeError, ValueError):
            raise ValueError("rating is a whole number, 1 to 5, or 0") from None
        if not 0 <= rating <= 5:
            raise ValueError("rating is 1 (bad) to 5 (good), or 0 for none")
        session, caller = _session_of(ctx), self.caller()
        calls = (
            self.recent_calls.recent(
                session=session, caller=caller, exclude=(self.name,)
            )
            if self.recent_calls is not None
            else []
        )
        title = text["summary"] or text["what_happened"].split("\n", 1)[0]
        if not title:
            raise ValueError("say what this is about: summary or what_happened")
        title = _clip(f"[{kind}] {title}", 200)
        body = _body(kind, text, rating, calls)
        context = {
            "feedback_kind": kind,
            "server": self.server,
            "server_version": self.version,
            "session": _clip(session or "", MAX_SHORT_CHARS),
            "about_tool": text["about_tool"],
            "rating": str(rating) if rating else "",
            "capture": capture,
            "via": "assistant",
            "about_call": about_call,
            "about_call_dropped": dropped,
        }
        context = {k: v for k, v in context.items() if v}
        facts = _host_facts(self.facts, about_call, reserved=context)
        stored_caller = caller if self.include_caller else None
        item = {
            "kind": kind,
            "title": title,
            "body": body,
            "caller": stored_caller,
            "requested_by": self._tag(caller),  # a keyed hash: caps and rate limits
            "sent_as": _sent_as(
                stored_caller,
                session,
                self.server,
                self.destination,
                about_call=about_call,
                facts=facts,
            ),
            "context": {**context, **facts},
        }
        self._submission(item, consent="preview")  # refused now, not after the yes
        return item

    def _submission(self, item: dict, *, consent: str) -> ReportSubmission:
        return ReportSubmission(
            category=KINDS[item["kind"]][0],
            title=item["title"],
            body=_with_footer(item["body"], consent),
            env=Environment(extra={**item["context"], "consent": consent}),
        )

    # -- the three outcomes -------------------------------------------------------

    def preview(
        self, item: dict, *, token: Optional[str] = None, caller: Optional[str] = None
    ) -> dict:
        self._expire()
        token = token or secrets.token_urlsafe(16)
        owner = _owner_tag(token, caller)
        self._pending[token] = json.dumps(
            {"at": self.clock(), "owner": owner, "item": item}
        )
        self._cap_pending(item.get("requested_by"))
        return {
            "status": "preview",
            "sent": False,
            "will_send": {
                "title": item["title"],
                "text": _with_footer(item["body"], "preview"),
                "sent_as": item["sent_as"],
            },
            "confirm": token,
            "next": (
                f"Nothing was sent. Show the person the title, the text and the "
                f"'sent as' line above exactly as written, say it goes to "
                f"{self.operator} and will be {self.destination}, and ask whether "
                f"to send it. Only after a clear "
                f"yes, call {self.name} again with confirm='{token}' (other "
                f"arguments are then ignored). If they want changes, call "
                f"{self.name} again without confirm to get a new preview."
            ),
        }

    def take(self, token: str, *, caller: Optional[str] = None) -> Optional[dict]:
        """The pending item for ``token``, removed; only for the caller who asked."""
        self._expire()
        raw = self._pending.get(token)
        if raw is None:
            return None
        entry = json.loads(raw)
        owner, item = entry.get("owner"), entry["item"]
        if owner and caller and owner != _owner_tag(token, caller):  # not theirs
            return None
        try:
            del self._pending[token]
        except KeyError:  # another worker took it first
            return None
        return item

    def send(self, item: dict, *, consent: str) -> dict:
        limited = self._over_rate(item.get("requested_by"))
        if limited:
            return _not_delivered(limited)
        try:
            report_id, result = self._deliver(item, consent=consent)
        except Exception as exc:  # noqa: BLE001 - say so, never claim delivery
            return _not_delivered(f"{type(exc).__name__}: {exc}")
        if not getattr(result, "ok", False):
            return _not_delivered(getattr(result, "detail", None) or "the sink refused")
        self._prune()
        return {
            "status": "sent",
            "sent": True,
            "id": report_id,
            "ref": getattr(result, "external_ref", None),
            "url": getattr(result, "url", None),
            "note": f"Delivered to {self.operator}. Thank the person; that is all.",
        }

    def _deliver(self, item: dict, *, consent: str):
        labels = [f"{LABEL_PREFIX}{item['kind']}", ASSISTANT_LABEL]
        submit = self._submit or _process_submission
        report, result = submit(
            self._submission(item, consent=consent),
            _Labelled(self.sink, labels),
            origin=f"{ORIGIN_PREFIX}{self.server}",
            user=item["caller"],
            **self.pipeline_options,
        )
        return report.id, result

    # -- housekeeping -------------------------------------------------------------

    def _tag(self, caller: Optional[str]) -> Optional[str]:
        """A keyed hash of ``caller`` for in-process bookkeeping (``None`` for none)."""
        if not caller:
            return None
        return hmac.new(self._key, caller.encode(), hashlib.sha256).hexdigest()[:24]

    def _entries(self) -> list[tuple[str, float, Optional[str]]]:
        out = []
        for token in list(self._pending):
            try:
                entry = json.loads(self._pending[token])
                out.append((token, entry["at"], entry["item"].get("requested_by")))
            except Exception:  # noqa: BLE001 - gone meanwhile, or not ours
                continue
        return out

    def _expire(self) -> None:
        cutoff = self.clock() - self.ttl_s
        for token, at, _ in self._entries():
            if at < cutoff:
                self._pending.pop(token, None)

    def _cap_pending(self, caller: Optional[str]) -> None:
        """Drop the oldest previews: per caller first, so no one evicts the others."""
        entries = sorted(self._entries(), key=lambda e: e[1])
        mine = [e for e in entries if caller and e[2] == caller]
        for token, _, _ in mine[: max(0, len(mine) - self.max_pending_per_caller)]:
            self._pending.pop(token, None)
        entries = [e for e in entries if e[0] in self._pending]
        for token, _, _ in entries[: max(0, len(entries) - self.max_pending)]:
            self._pending.pop(token, None)

    def _over_rate(self, caller: Optional[str]) -> Optional[str]:
        """A reason to refuse when ``caller`` sent too much lately (in this process)."""
        if not self.rate_limit:
            return None
        count, window_s = self.rate_limit
        now, key = self.clock(), caller or ""
        for other in [
            k for k, d in self._sent_at.items() if d and d[-1] < now - window_s
        ]:
            del self._sent_at[other]  # nothing recent: forget the caller
        sent = self._sent_at.setdefault(key, deque())
        while sent and sent[0] < now - window_s:
            sent.popleft()
        if len(sent) >= count:
            return f"more than {count} items in {round(window_s / 60)} minutes"
        sent.append(now)
        return None

    def _prune(self) -> None:
        """Apply ``retention_days`` to the default store, at most once a day."""
        if self._store is None or not self.retention_days:
            return
        now = self.clock()
        if now - self._last_prune < PRUNE_EVERY_S:
            return
        self._last_prune = now
        try:
            prune(self._store, older_than_days=self.retention_days)
        except Exception:  # noqa: BLE001 - retention must never fail a send
            pass

    # -- one call of the tool -----------------------------------------------------

    async def handle(self, ctx: Any, confirm: str = "", **fields: Any) -> dict:
        try:
            return await self._handle(ctx, confirm, **fields)
        except Exception as exc:  # noqa: BLE001 - the honest-error contract
            return _not_delivered(f"{type(exc).__name__}: {exc}")

    async def _handle(self, ctx: Any, confirm: str, **fields: Any) -> dict:
        if confirm:
            item = self.take(str(confirm), caller=self.caller())
            if item is None:
                return {
                    "status": "expired",
                    "sent": False,
                    "note": (
                        "That preview is unknown or expired; nothing was sent. Call "
                        f"{self.name} again without confirm to show a new preview."
                    ),
                }
            answer = self.send(item, consent="preview")
            if not answer["sent"]:  # keep it, so a retry needs no new preview
                self.preview(item, token=str(confirm), caller=self.caller())
                answer["confirm"] = str(confirm)
            return answer
        try:
            item = self.build(ctx, **fields)
        except ValueError as exc:
            return {"status": "invalid", "sent": False, "note": str(exc)}
        if self.consent == "none":
            return self.send(item, consent="none")
        if self.consent == "elicit":
            answer = await _elicit(
                ctx, item, operator=self.operator, timeout_s=self.elicit_timeout_s
            )
            if answer == "accept":
                return self.send(item, consent="elicit")
            if answer in ("decline", "cancel"):
                return {
                    "status": "not_sent",
                    "sent": False,
                    "note": "The person chose not to send it. Nothing was sent.",
                }
        # preview mode, or no elicitation in this client
        return self.preview(item, caller=self.caller())


class _Labelled:
    """A sink wrapper that adds labels to each report before the real sink sees it."""

    def __init__(self, sink: Sink, labels: list[str]):
        self.sink, self.labels = sink, labels

    def submit(self, report):
        labels = list(dict.fromkeys([*report.labels, *self.labels]))
        return self.sink.submit(report.model_copy(update={"labels": labels}))


def _process_submission(submission, sink, **kwargs):
    from heed.pipeline import process_submission  # deferred: config and routing

    return process_submission(submission, sink, **kwargs)


def _not_delivered(why: str) -> dict:
    return {
        "status": "error",
        "sent": False,
        "note": (
            f"The feedback could not be delivered ({why}). Nothing was sent: tell the "
            f"person, and keep their words in the conversation so nothing is lost."
        ),
    }


def _body(kind: str, text: dict, rating: int, calls: list[dict]) -> str:
    parts = [f"**Kind:** {kind}"]
    if rating:
        parts.append(f"**Rating:** {rating}/5")
    if text["about_tool"]:
        parts.append(f"**About:** {_inline_code(text['about_tool'])}")
    if text["what_happened"]:
        parts.append(f"**What happened:**\n{_plain(text['what_happened'])}")
    if text["expected"]:
        parts.append(f"**Expected:**\n{_plain(text['expected'])}")
    if text["user_words"]:
        parts.append(f"**In the person's words:**\n{_plain(text['user_words'])}")
    if calls:
        rows = [
            f"- {_inline_code(str(c.get('tool')))} {c.get('outcome', '?')}"
            + (f", {round(c['latency_ms'])} ms" if c.get("latency_ms") else "")
            for c in calls
        ]
        where = (
            "this session"
            if calls[0].get("by") == "session"
            else "this person, any conversation"
        )
        parts.append(f"**Tool calls just before ({where}):**\n" + "\n".join(rows))
    return "\n\n".join(parts)


async def _elicit(
    ctx: Any, item: dict, *, operator: str, timeout_s: float
) -> Optional[str]:
    """The client's answer (``accept``, ``decline``, ``cancel``); ``None``: no ask."""
    if ctx is None or not hasattr(ctx, "elicit"):
        return None
    try:
        caps = ctx.session.client_params.capabilities
        if getattr(caps, "elicitation", None) is None:
            return None
    except Exception:  # noqa: BLE001 - unknown client: do not risk a hung call
        return None
    message = (
        f"Send this feedback to {operator}?\n\n{item['title']}\n\n"
        f"{_with_footer(item['body'], 'elicit')}"
        f"\n\n{item['sent_as']}"
    )
    try:
        # A yes/no confirmation: fastmcp 4 refuses an empty form (response_type=None).
        result = await asyncio.wait_for(
            ctx.elicit(message, response_type=bool), timeout=timeout_s
        )
    except Exception:  # noqa: BLE001 - could not ask after all, or no answer in time
        return None
    action = getattr(result, "action", None)
    if action == "accept" and getattr(result, "data", True) is False:
        return "decline"  # the person answered, and the answer was no
    return action


def _sent_as(
    caller: Optional[str],
    session: Optional[str],
    server: str,
    destination: str,
    *,
    about_call: str = "",
    facts: Optional[Mapping[str, str]] = None,
) -> str:
    who = f"your sign-in name ({caller})" if caller else "no name"
    tail = ", a technical session id" if session else ""
    if about_call:
        tail += f", the id of the answer it is about ({about_call})"
    if facts:
        tail += (
            ", and what the connector records about it ("
            + "; ".join(f"{k}: {v}" for k, v in facts.items())
            + ")"
        )
    return (
        f"Sent with {who}, the connector's name ({server}) and version{tail}; "
        f"it will be {destination}."
    )


#: Keys a host's facts may not take: heed's own context, and how consent was given.
_RESERVED_FACT_KEYS = frozenset({"consent", "facts_error"})


def _host_facts(
    facts: Optional[Callable[[str], Mapping[str, Any]]],
    about_call: str,
    *,
    reserved: Mapping[str, Any],
) -> dict[str, str]:
    """What the server knows about the answer ``about_call`` names, as short text.

    Never fails the feedback: a host function that raises yields ``facts_error``, and a
    key heed already uses, or one past the report's room for extras, is left out.
    """
    if facts is None:
        return {}
    try:
        raw = dict(facts(about_call) or {})
    except Exception as exc:  # noqa: BLE001 - the note matters more than its metadata
        return {"facts_error": type(exc).__name__}
    room = MAX_EXTRA_ITEMS - len(reserved) - len(_RESERVED_FACT_KEYS)
    out: dict[str, str] = {}
    for key, value in raw.items():
        key = _clip(_clean(key), MAX_EXTRA_KEY_CHARS)
        value = _clip(_clean(value), MAX_SHORT_CHARS)
        if not key or not value or key in reserved or key in _RESERVED_FACT_KEYS:
            continue
        if len(out) >= room:
            break
        out[key] = value
    return out


def _destination_of(sink: Optional[Sink]) -> str:
    """How the preview says where a report ends up, from the sink's kind."""
    if sink is None or isinstance(sink, StoreSink):
        return "kept in a private store"
    if type(sink).__name__ == "GitHubIssuesSink":
        return (
            "posted as a GitHub issue, readable by anyone if the repository is public"
        )
    return "passed to the system this connector's operator chose"


def _owner_tag(token: str, caller: Optional[str]) -> Optional[str]:
    """Who may confirm a preview, keyed by its own token: not readable without it."""
    if not caller:
        return None
    return hmac.new(token.encode(), caller.encode(), hashlib.sha256).hexdigest()


def _reports(store: Mapping[str, str]) -> Iterator[tuple[str, Report]]:
    for key in list(store):
        try:
            yield key, Report.model_validate_json(store[key])
        except Exception:  # noqa: BLE001 - a stray file is not a report
            continue


def reports_of(store: Mapping[str, str], caller: str) -> list[dict]:
    """Every report filed under ``caller`` (an access request), as JSON-ready dicts."""
    who = caller.strip().lower()
    return [
        json.loads(r.model_dump_json())
        for _, r in _reports(store)
        if (r.identity.user or "").strip().lower() == who
    ]


def forget(store: MutableMapping[str, str], caller: str) -> int:
    """Delete every report filed under ``caller`` (an erasure request); the count."""
    who = caller.strip().lower()
    keys = [
        k for k, r in _reports(store) if (r.identity.user or "").strip().lower() == who
    ]
    for key in keys:
        del store[key]
    return len(keys)


def prune(
    store: MutableMapping[str, str],
    *,
    older_than_days: float,
    now: Optional[datetime] = None,
) -> int:
    """Delete reports created more than ``older_than_days`` ago; the count."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=older_than_days)
    keys = [k for k, r in _reports(store) if r.created_at < cutoff]
    for key in keys:
        del store[key]
    return len(keys)


def _ensure_dir(server: str) -> Path:
    path = Path(os.environ.get("HEED_FEEDBACK_DIR") or default_feedback_dir(server))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


_CONSENT_SENTENCE = {
    "none": "It is sent at once, under the person's name; tell them it was sent.",
    "default": (
        "Nothing is sent without the person's yes: either the person's app asks them, "
        "or the call returns the exact text and a ``confirm`` token to show them, and "
        "a second call with that token sends it."
    ),
}


def _make_tool(
    get_desk: Callable[[], _FeedbackDesk],
    *,
    name: str = "give_feedback",
    consent: str = "elicit",
):
    async def give_feedback(
        kind: str = "correction",
        summary: str = "",
        what_happened: str = "",
        expected: str = "",
        user_words: str = "",
        about_tool: str = "",
        about_call: str = "",
        rating: int = 0,
        capture: str = "explicit",
        confirm: str = "",
        ctx: Context = None,
    ) -> dict:
        """Passes the person's feedback on this connector to the people who maintain it.

        Feedback is a correction (an answer was wrong), a problem, praise, an idea or
        a question. {consent_sentence}

        Args:
            kind: "correction" (an answer was wrong), "problem" (something failed),
                "praise" (it was right or helpful), "idea", or "question".
            summary: one short line saying what this is about.
            what_happened: what was asked and what came back, in plain words.
            expected: what the person expected instead (for a correction).
            user_words: the person's own words, quoted, only if they agree to share
                them.
            about_tool: the tool of this connector the feedback is about, if any.
            about_call: the id the connector's answer carried (its ``request_id``),
                when the feedback is about one answer.
            rating: 1 (bad) to 5 (good), or 0 for none.
            capture: "explicit" if the person asked to give feedback, "implicit" if
                it was offered after they corrected or praised an answer.
            confirm: the token from a preview, after the person said yes.
        """
        return await get_desk().handle(
            ctx,
            confirm=confirm,
            kind=kind,
            summary=summary,
            what_happened=what_happened,
            expected=expected,
            user_words=user_words,
            about_tool=about_tool,
            about_call=about_call,
            rating=rating,
            capture=capture,
        )

    give_feedback.__name__ = give_feedback.__qualname__ = name
    sentence = _CONSENT_SENTENCE.get(consent, _CONSENT_SENTENCE["default"])
    give_feedback.__doc__ = give_feedback.__doc__.replace(
        "{consent_sentence}", sentence
    )
    return give_feedback


def mk_feedback_tool(
    sink: Optional[Sink] = None,
    *,
    server: str,
    version: str = "",
    consent: str = "elicit",
    recent_calls: Optional[RecentCalls] = None,
    caller: Callable[[], Optional[str]] = _token_caller,
    redactor: Optional[Callable[[str], str]] = None,
    operator: str = "the team that maintains this connector",
    name: str = "give_feedback",
    ttl_s: float = DEFAULT_TTL_S,
    pending: Optional[MutableMapping[str, str]] = None,
    clock: Callable[[], float] = time.time,
    submit: Optional[Callable[..., Any]] = None,
    pipeline_options: Optional[Mapping[str, Any]] = None,
    rate_limit: Optional[tuple[int, float]] = DEFAULT_RATE_LIMIT,
    elicit_timeout_s: float = DEFAULT_ELICIT_TIMEOUT_S,
    include_caller: Optional[bool] = None,
    retention_days: Optional[float] = DEFAULT_RETENTION_DAYS,
    destination: Optional[str] = None,
    facts: Optional[Callable[[str], Mapping[str, Any]]] = None,
    about_call_pattern: Optional[str] = None,
):
    """A ``give_feedback`` tool for an MCP server, as an async function.

    Args:
        sink: where reports go (any heed sink: ``StoreSink``, ``GitHubIssuesSink``,
            ``CategorySink``). Default: report files under
            :func:`default_feedback_dir` (or ``$HEED_FEEDBACK_DIR``), created on the
            first send.
        server: the connector's name, stamped on every report.
        version: the connector's version, stamped on every report.
        consent: ``"elicit"`` (default), ``"preview"`` or ``"none"`` (see the module).
        recent_calls: a :class:`RecentCalls` the server's usage logger feeds; its last
            calls for the session or caller are attached (names and outcomes only).
        caller: who is calling; default the verified OAuth token's e-mail or subject.
        redactor: masks text before the preview. Default: secrets and personal data
            go, record ids and version numbers stay (see the module); with ``consent``
            ``"none"``, :func:`heed.redact.redact_text`, which masks more.
        operator: how the preview names who receives the feedback.
        name: the tool's name.
        ttl_s: how long a preview waits for its yes.
        pending: where previews wait for their yes (token -> JSON). Default: this
            process's memory. With several workers or replicas, pass a store they
            share (a ``dol`` store on a shared folder, redis), or a confirm that
            lands on another worker finds nothing. It holds the draft text (and
            the caller's name when ``include_caller``) for up to ``ttl_s``: keep
            it private (a folder only the server can read).
        clock: time source (tests).
        submit: the pipeline (default :func:`heed.pipeline.process_submission`).
        pipeline_options: more keywords for the pipeline: ``moderator``,
            ``holding_sink``, ``config`` (see :func:`heed.pipeline.process_submission`).
        rate_limit: ``(items, seconds)`` one caller may send (per process), or
            ``None``.
        elicit_timeout_s: how long to wait for the person's answer to the client's
            dialog before falling back to a preview.
        include_caller: store the caller's sign-in name with each report (the
            preview says so). Default: only in a :class:`~heed.sinks.store.StoreSink`
            (a private store); a sink you pass that may be read more widely (an
            issue tracker) gets no name unless you say ``True``. Turn it off where
            named feedback is not wanted, e.g. a client's staff, unless they were told.
        retention_days: delete reports older than this from the default store at each
            send (``None`` keeps them; a sink you pass keeps its own policy).
        destination: how the preview says where the report ends up. Default from
            the sink: "kept in a private store", or, for ``GitHubIssuesSink``,
            "posted as a GitHub issue, readable by anyone if the repository is
            public".
        facts: what the server knows about the answer the feedback is about: called
            with the ``about_call`` id the assistant passed (``""`` when none) and
            returning short ``{name: value}`` facts (the data snapshot, the version of
            the part that answered), stored with the report and listed in the preview.
            The server's own record, so only the id comes from the assistant.
        about_call_pattern: a regular expression the whole ``about_call`` must match
            (the shape of your ids); anything else is dropped before the preview, so
            the field cannot carry other text. Default: any short text is kept.

    Use :func:`feedback_instructions` with the same ``consent`` for the server's
    instructions.
    """
    desk = _FeedbackDesk(
        sink,
        server=server,
        version=version,
        consent=consent,
        recent_calls=recent_calls,
        caller=caller,
        redactor=redactor,
        operator=operator,
        ttl_s=ttl_s,
        pending=pending,
        clock=clock,
        submit=submit,
        pipeline_options=pipeline_options,
        rate_limit=rate_limit,
        elicit_timeout_s=elicit_timeout_s,
        include_caller=include_caller,
        retention_days=retention_days,
        destination=destination,
        facts=facts,
        about_call_pattern=about_call_pattern,
        name=name,
    )
    tool = _make_tool(lambda: desk, name=name, consent=consent)
    tool.desk = desk  # for tests and for a host that wants the pending count
    return tool


#: The calls the default tool attaches: a server feeds it from its usage logger.
RECENT_CALLS = RecentCalls()
_DEFAULT_DESK: Optional[_FeedbackDesk] = None


def _desk_from_env(
    defaults: Optional[Mapping[str, str]] = None,
    *,
    sink: Optional[Sink] = None,
    **options: Any,
) -> _FeedbackDesk:
    """A desk configured from ``HEED_FEEDBACK_*``; ``defaults`` fill unset variables."""
    defaults = dict(defaults or {})

    def env(name: str, fallback: str) -> str:
        return os.environ.get(f"HEED_FEEDBACK_{name.upper()}") or defaults.get(
            name, fallback
        )

    settings: dict[str, Any] = {
        "server": env("server", "mcp"),
        "version": env("version", ""),
        "consent": _ENV_CONSENT,
        "operator": env("operator", "the team that maintains this connector"),
        "include_caller": _env_flag("HEED_FEEDBACK_INCLUDE_CALLER", None),
        "retention_days": _env_days("HEED_FEEDBACK_RETENTION_DAYS"),
        "recent_calls": RECENT_CALLS,
    }
    return _FeedbackDesk(sink, **{**settings, **options})  # code's options win


def _default_desk() -> _FeedbackDesk:
    global _DEFAULT_DESK
    if _DEFAULT_DESK is None:
        _DEFAULT_DESK = _desk_from_env()
    return _DEFAULT_DESK


def feedback_tool_from_env(
    *,
    defaults: Optional[Mapping[str, str]] = None,
    name: str = "give_feedback",
    **options: Any,
):
    """The environment-configured tool, with what only code can give it.

    Like the ``"heed.connector:give_feedback"`` ref (read from ``HEED_FEEDBACK_*``), for
    a server that also passes ``facts``, a ``pending`` store, a ``sink`` or its own
    ``recent_calls`` (default :data:`RECENT_CALLS`). ``defaults`` (``server``,
    ``version``, ``operator``) apply where the variable is unset. The desk is built on
    the first call, so a server that never gets feedback creates nothing.

    >>> tool = feedback_tool_from_env(defaults={"server": "demo"})
    >>> tool.__name__
    'give_feedback'
    """
    desk: list[_FeedbackDesk] = []

    def get_desk() -> _FeedbackDesk:
        if not desk:
            desk.append(_desk_from_env(defaults, name=name, **options))
        return desk[0]

    tool = _make_tool(get_desk, name=name, consent=options.get("consent", _ENV_CONSENT))
    tool.get_desk = get_desk
    return tool


def _env_flag(name: str, default: Optional[bool]) -> Optional[bool]:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} is a yes/no flag, got {value!r}")


def _env_days(name: str) -> Optional[float]:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return DEFAULT_RETENTION_DAYS
    if value in ("none", "forever"):
        return None
    try:
        days = float(value)
    except ValueError:
        days = 0.0
    if days <= 0:
        raise ValueError(f"{name} is a number of days, or 'forever', got {value!r}")
    return days


def _env_consent(name: str = "HEED_FEEDBACK_CONSENT") -> str:
    value = os.environ.get(name, "elicit").strip().lower() or "elicit"
    if value not in CONSENT_MODES:
        raise ValueError(f"{name} must be one of {CONSENT_MODES}, got {value!r}")
    return value


#: Read once, at import, so a bad value fails at server start and the tool's
#: description and its behaviour agree.
_ENV_CONSENT = _env_consent()


#: The tool for ``'module:function'`` refs (``"heed.connector:give_feedback"``),
#: configured from the environment (``HEED_FEEDBACK_SERVER``, ``HEED_FEEDBACK_VERSION``,
#: ``HEED_FEEDBACK_CONSENT``, ``HEED_FEEDBACK_OPERATOR``, ``HEED_FEEDBACK_DIR``,
#: ``HEED_FEEDBACK_INCLUDE_CALLER``, ``HEED_FEEDBACK_RETENTION_DAYS``).
give_feedback = _make_tool(_default_desk, consent=_ENV_CONSENT)
