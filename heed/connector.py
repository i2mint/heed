"""Feedback from inside an assistant conversation: one tool any MCP connector adds.

A person using a connector in Claude (claude.ai, Claude Desktop, Claude Code) says
"wait, that's not right", or "that's exactly what I needed". The assistant calls
``give_feedback``; the person sees the exact text that would be sent, and the name it
is sent under, and says yes or no; on yes it becomes a heed :class:`~heed.base.Report`,
through the same pipeline as a widget report
(:func:`heed.ingest.process_submission`: validation, moderation, the sink), so an
assistant cannot file what the web endpoint would refuse.

Add it to a py2mcp / FastMCP server in one line::

    from heed.connector import mk_feedback_tool, feedback_instructions
    tools = [*my_tools, mk_feedback_tool(server="my-connector", version="1.2.0")]
    mcp = mk_mcp_server(tools, instructions=MY_RULES + feedback_instructions())

or, from ``'module:function'`` refs, ``"heed.connector:give_feedback"`` (configured by
``HEED_FEEDBACK_SERVER``, ``HEED_FEEDBACK_DIR``, ``HEED_FEEDBACK_CONSENT``).

**Consent, per item** (``consent=``):

- ``"elicit"`` (default): the server asks the person itself (MCP elicitation), so the
  yes comes from the client's own dialog, not from the assistant. claude.ai shows such
  forms since late 2026, on protocol 2026-07-28 and only when the call declares the
  capability; a client that cannot ask, or a person who does not answer within
  ``elicit_timeout_s``, gets ``"preview"`` instead. Nothing is ever sent without a yes.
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
that session or caller (tool name, outcome, latency, never arguments or results). The
person's own words are included only as the assistant quotes them in ``user_words``,
and are shown in the preview like everything else. Text is masked with
:func:`heed.redact.redact_text` (e-mail addresses, tokens) *before* the preview. The
preview also says whose name it is sent under (``include_caller=False`` attaches none)
and that a technical session id goes with it; nothing else is stored.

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
import json
import os
import secrets
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from heed.base import Category, Environment, Report, ReportSubmission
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
DEFAULT_RECENT = 8  # tool calls attached to a report
DEFAULT_RETENTION_DAYS = 365  # reports older than this leave the default store
MAX_FIELD_CHARS = (
    2_000  # per free-text field; the whole body stays far below heed's cap
)
SESSION_HEADER = "mcp-session-id"
LABEL_PREFIX = "feedback:"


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
        "personal details or document content they did not ask to share."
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
        redactor: Callable[[str], str] = redact_text,
        operator: str = "the team that maintains this connector",
        ttl_s: float = DEFAULT_TTL_S,
        max_pending: int = DEFAULT_MAX_PENDING,
        clock: Callable[[], float] = time.time,
        submit: Optional[Callable[..., Any]] = None,
        elicit_timeout_s: float = DEFAULT_ELICIT_TIMEOUT_S,
        include_caller: bool = True,
        retention_days: Optional[float] = DEFAULT_RETENTION_DAYS,
    ):
        if consent not in CONSENT_MODES:
            raise ValueError(f"consent must be one of {CONSENT_MODES}, got {consent!r}")
        self._sink = sink
        self.server, self.version, self.consent = server, version, consent
        self.recent_calls, self.caller, self.redactor = recent_calls, caller, redactor
        self.operator = operator
        self.ttl_s, self.max_pending, self.clock = ttl_s, max_pending, clock
        self._submit = submit
        self.elicit_timeout_s = elicit_timeout_s
        self.include_caller, self.retention_days = include_caller, retention_days
        self._store: Optional[MutableMapping] = None  # set when we own the store
        self._pending: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    @property
    def sink(self) -> Sink:
        if self._sink is None:  # created on first send: no folder for an unused tool
            self._store = make_report_store(str(_ensure_dir(self.server)))
            self._sink = StoreSink(self._store)
        return self._sink

    # -- building the item ------------------------------------------------------

    def build(self, ctx: Any, **fields: Any) -> dict:
        """The item to send, every text masked, plus the preview the person sees."""
        kind = (fields.get("kind") or "correction").strip().lower()
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {sorted(KINDS)}, got {kind!r}")
        text = {
            k: self.redactor(_clip(fields.get(k, "")))
            for k in (
                "summary",
                "what_happened",
                "expected",
                "user_words",
                "about_tool",
            )
        }
        capture = (fields.get("capture") or "explicit").strip().lower()
        if capture not in CAPTURES:
            raise ValueError(f"capture must be one of {CAPTURES}, got {capture!r}")
        rating = int(fields.get("rating") or 0)
        if not 0 <= rating <= 5:
            raise ValueError("rating is 1 (bad) to 5 (good), or 0 for none")
        if capture == "implicit" and self.consent == "none":
            raise ValueError(
                "with consent 'none' only feedback the person asked to give is sent "
                "(capture 'explicit')"
            )
        session, caller = _session_of(ctx), self.caller()
        calls = (
            self.recent_calls.recent(
                session=session, caller=caller, exclude=("give_feedback",)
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
            "session": session or "",
            "about_tool": text["about_tool"],
            "rating": str(rating) if rating else "",
            "capture": capture,
            "via": "assistant",
        }
        stored_caller = caller if self.include_caller else None
        return {
            "kind": kind,
            "title": title,
            "body": body,
            "caller": stored_caller,
            "sent_as": _sent_as(stored_caller, session, self.server),
            "context": {k: v for k, v in context.items() if v},
        }

    # -- the three outcomes -------------------------------------------------------

    def preview(self, item: dict) -> dict:
        self._expire()
        token = secrets.token_urlsafe(12)
        self._pending[token] = (self.clock(), item)
        while len(self._pending) > self.max_pending:
            self._pending.popitem(last=False)
        return {
            "status": "preview",
            "sent": False,
            "will_send": {
                "title": item["title"],
                "text": item["body"],
                "sent_as": item["sent_as"],
            },
            "confirm": token,
            "next": (
                f"Nothing was sent. Show the person the title, the text and the "
                f"'sent as' line above exactly as written, say it goes to "
                f"{self.operator}, and ask whether to send "
                f"it. Only after a clear yes, call give_feedback again with "
                f"confirm='{token}' (other arguments are then ignored). If they want "
                f"changes, call give_feedback again without confirm to get a new "
                f"preview."
            ),
        }

    def take(self, token: str) -> Optional[dict]:
        self._expire()
        entry = self._pending.pop(token, None)
        return entry[1] if entry else None

    def send(self, item: dict, *, consent: str) -> dict:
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
        submission = ReportSubmission(
            category=KINDS[item["kind"]][0],
            title=item["title"],
            body=item["body"],
            env=Environment(extra={**item["context"], "consent": consent}),
        )
        labels = [f"{LABEL_PREFIX}{item['kind']}", "via:assistant"]
        submit = self._submit or _process_submission
        report, result = submit(
            submission,
            _Labelled(self.sink, labels),
            origin=f"mcp:{self.server}",
            user=item["caller"],
        )
        return report.id, result

    def _prune(self) -> None:
        """Apply ``retention_days`` to the default store (a given sink: its own)."""
        if self._store is None or not self.retention_days:
            return
        try:
            prune(self._store, older_than_days=self.retention_days)
        except Exception:  # noqa: BLE001 - retention must never fail a send
            pass

    def _expire(self) -> None:
        cutoff = self.clock() - self.ttl_s
        for token in [t for t, (at, _) in self._pending.items() if at < cutoff]:
            del self._pending[token]

    # -- one call of the tool -----------------------------------------------------

    async def handle(self, ctx: Any, confirm: str = "", **fields: Any) -> dict:
        if confirm:
            item = self.take(confirm)
            if item is None:
                return {
                    "status": "expired",
                    "sent": False,
                    "note": (
                        "That preview is unknown or expired; nothing was sent. Call "
                        "give_feedback again without confirm to show a new preview."
                    ),
                }
            return self.send(item, consent="preview")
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
        return self.preview(item)  # preview mode, or no elicitation in this client


class _Labelled:
    """A sink wrapper that adds labels to each report before the real sink sees it."""

    def __init__(self, sink: Sink, labels: list[str]):
        self.sink, self.labels = sink, labels

    def submit(self, report):
        labels = list(dict.fromkeys([*report.labels, *self.labels]))
        return self.sink.submit(report.model_copy(update={"labels": labels}))


def _process_submission(submission, sink, **kwargs):
    from heed.ingest import process_submission  # deferred: the web stack loads here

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
        parts.append(f"**About:** `{text['about_tool']}`")
    if text["what_happened"]:
        parts.append(f"**What happened:**\n{text['what_happened']}")
    if text["expected"]:
        parts.append(f"**Expected:**\n{text['expected']}")
    if text["user_words"]:
        parts.append(f"**In the person's words:**\n{_quote(text['user_words'])}")
    if calls:
        rows = [
            f"- `{c.get('tool')}` {c.get('outcome', '?')}"
            + (f", {round(c['latency_ms'])} ms" if c.get("latency_ms") else "")
            for c in calls
        ]
        where = (
            "this session"
            if calls[0].get("by") == "session"
            else "this person, any conversation"
        )
        parts.append(f"**Tool calls just before ({where}):**\n" + "\n".join(rows))
    parts.append(
        "_Written by the assistant from the conversation; the person saw this text "
        "before it was sent._"
    )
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
        f"Send this feedback to {operator}?\n\n{item['title']}\n\n{item['body']}"
        f"\n\n{item['sent_as']}"
    )
    try:
        result = await asyncio.wait_for(
            ctx.elicit(message, response_type=None), timeout=timeout_s
        )
    except Exception:  # noqa: BLE001 - could not ask after all, or no answer in time
        return None
    return getattr(result, "action", None)


def _sent_as(caller: Optional[str], session: Optional[str], server: str) -> str:
    who = f"your sign-in name ({caller})" if caller else "no name"
    tail = ", a technical session id" if session else ""
    return f"Sent with {who}, the connector's name ({server}) and version{tail}."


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
    redactor: Callable[[str], str] = redact_text,
    operator: str = "the team that maintains this connector",
    name: str = "give_feedback",
    ttl_s: float = DEFAULT_TTL_S,
    clock: Callable[[], float] = time.time,
    submit: Optional[Callable[..., Any]] = None,
    elicit_timeout_s: float = DEFAULT_ELICIT_TIMEOUT_S,
    include_caller: bool = True,
    retention_days: Optional[float] = DEFAULT_RETENTION_DAYS,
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
        redactor: masks text before the preview (default
            :func:`heed.redact.redact_text`).
        operator: how the preview names who receives the feedback.
        name: the tool's name.
        ttl_s: how long a preview waits for its yes.
        clock: time source (tests).
        submit: the pipeline (default :func:`heed.ingest.process_submission`).
        elicit_timeout_s: how long to wait for the person's answer to the client's
            dialog before falling back to a preview.
        include_caller: store the caller's sign-in name with each report (the
            preview says so). Turn it off where named feedback is not wanted, e.g. a
            client's staff, unless they were told.
        retention_days: delete reports older than this from the default store at each
            send (``None`` keeps them; a sink you pass keeps its own policy).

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
        clock=clock,
        submit=submit,
        elicit_timeout_s=elicit_timeout_s,
        include_caller=include_caller,
        retention_days=retention_days,
    )
    tool = _make_tool(lambda: desk, name=name, consent=consent)
    tool.desk = desk  # for tests and for a host that wants the pending count
    return tool


#: The calls the default tool attaches: a server feeds it from its usage logger.
RECENT_CALLS = RecentCalls()
_DEFAULT_DESK: Optional[_FeedbackDesk] = None


def _default_desk() -> _FeedbackDesk:
    global _DEFAULT_DESK
    if _DEFAULT_DESK is None:
        _DEFAULT_DESK = _FeedbackDesk(
            None,
            server=os.environ.get("HEED_FEEDBACK_SERVER", "mcp"),
            version=os.environ.get("HEED_FEEDBACK_VERSION", ""),
            consent=os.environ.get("HEED_FEEDBACK_CONSENT", "elicit"),
            recent_calls=RECENT_CALLS,
            operator=os.environ.get(
                "HEED_FEEDBACK_OPERATOR", "the team that maintains this connector"
            ),
            include_caller=_env_flag("HEED_FEEDBACK_INCLUDE_CALLER", True),
            retention_days=_env_days("HEED_FEEDBACK_RETENTION_DAYS"),
        )
    return _DEFAULT_DESK


def _env_flag(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    return default if not value else value not in ("0", "false", "no", "off")


def _env_days(name: str) -> Optional[float]:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return DEFAULT_RETENTION_DAYS
    return None if value in ("none", "0", "forever") else float(value)


#: The tool for ``'module:function'`` refs (``"heed.connector:give_feedback"``),
#: configured from the environment (``HEED_FEEDBACK_SERVER``, ``HEED_FEEDBACK_VERSION``,
#: ``HEED_FEEDBACK_CONSENT``, ``HEED_FEEDBACK_OPERATOR``, ``HEED_FEEDBACK_DIR``,
#: ``HEED_FEEDBACK_INCLUDE_CALLER``, ``HEED_FEEDBACK_RETENTION_DAYS``).
give_feedback = _make_tool(
    _default_desk, consent=os.environ.get("HEED_FEEDBACK_CONSENT", "elicit")
)
