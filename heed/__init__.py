"""heed — embeddable, no-install, framework-agnostic end-user feedback.

``heed`` lets any visitor of a deployed web app report a bug or request a feature, with
useful context gathered automatically, routed to a pluggable backend (GitHub Issues
first). It works standalone and integrates with ``enlace`` as an optional add-on; the
only part of enlace it uses is the stdlib-only ``enlace.ratelimit`` (trusted-proxy
client address and limiters), shared so the mechanism is implemented once.

Phase 1 ships the backend core and the embeddable widget (``widget/``, served by
:func:`make_widget_router`). The competitive
landscape and design rationale live in ``misc/docs/``.

Public API (Phase 1):
    Models    Report, ReportSubmission, Identity, Environment, Category, Status,
              Attachment, LogEntry, NetEntry
    Sinks     Sink, BaseSink, SinkResult, StoreSink, GitHubIssuesSink,
              github_sink_from_token
    Backend   process_submission, make_router, make_app, HeedConfig
    Hardening RateLimiter, InMemoryRateLimiter, RedisRateLimiter, make_rate_limiter,
              BotVerifier, SiteverifyBotVerifier, make_bot_verifier,
              make_image_sanitizer, strip_image, reencode_image, attachment_headers
              (see misc/docs/embedding-security.md)
    Privacy   redact_text, redact_url (masking of opt-in console/network capture)
    Routing   sinks_by_origin, Verdict, accept_all, hold_all,
              make_heuristic_moderator, chain_moderators, release_held,
              recover_claimed, discard_held
    Storage   make_report_store, make_holding_store, make_attachment_store,
              ClaimMove, pop_claim_move, rename_claim_move (atomic claims, #24)
    Serving   make_attachment_router, make_attachment_app, AttachmentSigner,
              screenshot_url_resolver (a separate origin for screenshots, #19)
    Widget    make_widget_router (serves the built embeddable widget),
              widget_contract (what the widget sends; SSOT for widget/)
    Threads   Comment, CommentSubmission, add_comment, list_comments,
              delete_comment, email_moderator, token_moderator,
              make_thread_router (a public, persistent comment thread per key)
    Review    ReviewPage, publish_review, review_url, make_review_app (media + a
              thread under it, behind a capability link; CLI ``heed-feedback review``)
    Triage    triage, Triage, Severity (a proposal per report: injected LLM,
              fenced and whitelisted, or keyword rules without one);
              find_duplicates, mark_duplicate (retrieval + optional confirmation;
              marking is explicit, never a silent merge); FeedbackQueue (list / get /
              triage / dedup / create / close; ``heed.mcp`` serves it over MCP)
    Assistant mk_feedback_tool, give_feedback, RecentCalls, FEEDBACK_INSTRUCTIONS,
              feedback_instructions, reports_of, forget, prune
              (feedback from inside a conversation: a tool any FastMCP / py2mcp
              connector adds, with consent per item, see ``heed.connector``);
              score_lines (feedback as score lines for a monitoring loop)

Names are imported on first use (PEP 562), so ``import heed.connector`` or
``import heed.base`` does not load the web server stack.

Example:
    >>> from heed import StoreSink, ReportSubmission, process_submission
    >>> store = {}
    >>> report, result = process_submission(
    ...     ReportSubmission(title="Login button does nothing"), StoreSink(store)
    ... )
    >>> result.ok and report.id in store
    True
"""

from importlib import import_module

# Eager on purpose: the function ``triage`` shares its name with the module
# ``heed.triage``, and importing that module (as heed.queue does) binds the module to
# the package attribute. Importing it here first, then the function over it, keeps
# ``heed.triage`` the function, as it always was. Both are light (pydantic only).
from heed.triage import Severity, Triage, triage

__version__ = "0.0.1"

#: Public name -> the module that defines it. Imported on first access, so a light
#: consumer (an MCP connector importing ``heed.connector``) does not pay for FastAPI.
_EXPORTS = {
    "Attachment": "heed.base",
    "Category": "heed.base",
    "Environment": "heed.base",
    "Identity": "heed.base",
    "LogEntry": "heed.base",
    "NetEntry": "heed.base",
    "Report": "heed.base",
    "ReportSubmission": "heed.base",
    "Status": "heed.base",
    "new_report_id": "heed.base",
    "PublicItem": "heed.board",
    "changelog": "heed.board",
    "roadmap": "heed.board",
    "HeedConfig": "heed.config",
    "find_duplicates": "heed.dedup",
    "mark_duplicate": "heed.dedup",
    "make_image_sanitizer": "heed.images",
    "reencode_image": "heed.images",
    "strip_image": "heed.images",
    "make_app": "heed.ingest",
    "make_router": "heed.ingest",
    "process_submission": "heed.ingest",
    "FeedbackQueue": "heed.queue",
    "redact_text": "heed.redact",
    "redact_url": "heed.redact",
    "ReviewPage": "heed.review",
    "make_review_app": "heed.review",
    "publish_review": "heed.review",
    "review_url": "heed.review",
    "Verdict": "heed.routing",
    "accept_all": "heed.routing",
    "chain_moderators": "heed.routing",
    "discard_held": "heed.routing",
    "hold_all": "heed.routing",
    "make_heuristic_moderator": "heed.routing",
    "recover_claimed": "heed.routing",
    "release_held": "heed.routing",
    "sinks_by_origin": "heed.routing",
    "BotVerifier": "heed.security",
    "InMemoryRateLimiter": "heed.security",
    "RateLimiter": "heed.security",
    "RedisRateLimiter": "heed.security",
    "SiteverifyBotVerifier": "heed.security",
    "attachment_headers": "heed.security",
    "make_bot_verifier": "heed.security",
    "make_rate_limiter": "heed.security",
    "ANY_HOST": "heed.serving",
    "AttachmentSigner": "heed.serving",
    "make_attachment_app": "heed.serving",
    "make_attachment_router": "heed.serving",
    "screenshot_url_resolver": "heed.serving",
    "BaseSink": "heed.sinks",
    "CategorySink": "heed.sinks",
    "CategoryTreatment": "heed.sinks",
    "GitHubIssuesSink": "heed.sinks",
    "Sink": "heed.sinks",
    "SinkResult": "heed.sinks",
    "StoreSink": "heed.sinks",
    "github_sink_from_token": "heed.sinks",
    "ClaimMove": "heed.storage",
    "make_attachment_store": "heed.storage",
    "make_holding_store": "heed.storage",
    "make_report_store": "heed.storage",
    "pop_claim_move": "heed.storage",
    "rename_claim_move": "heed.storage",
    "Comment": "heed.threads",
    "CommentSubmission": "heed.threads",
    "add_comment": "heed.threads",
    "delete_comment": "heed.threads",
    "email_moderator": "heed.threads",
    "list_comments": "heed.threads",
    "make_thread_router": "heed.threads",
    "token_moderator": "heed.threads",
    "make_widget_router": "heed.widget",
    "widget_contract": "heed.widget",
    "mk_feedback_tool": "heed.connector",
    "give_feedback": "heed.connector",
    "RecentCalls": "heed.connector",
    "FEEDBACK_INSTRUCTIONS": "heed.connector",
    "feedback_instructions": "heed.connector",
    "reports_of": "heed.connector",
    "forget": "heed.connector",
    "prune": "heed.connector",
    "score_lines": "heed.scores",
}

__all__ = [
    "ANY_HOST",
    "AttachmentSigner",
    "make_attachment_app",
    "make_attachment_router",
    "make_widget_router",
    "widget_contract",
    "screenshot_url_resolver",
    "__version__",
    # models
    "Report",
    "ReportSubmission",
    "Identity",
    "Environment",
    "Category",
    "Status",
    "Attachment",
    "LogEntry",
    "NetEntry",
    "new_report_id",
    # sinks
    "Sink",
    "BaseSink",
    "SinkResult",
    "StoreSink",
    "GitHubIssuesSink",
    "github_sink_from_token",
    "CategorySink",
    "CategoryTreatment",
    # board (the read side)
    "PublicItem",
    "roadmap",
    "changelog",
    # backend
    "HeedConfig",
    "process_submission",
    "make_router",
    "make_app",
    # hardening
    "RateLimiter",
    "InMemoryRateLimiter",
    "RedisRateLimiter",
    "make_rate_limiter",
    "BotVerifier",
    "SiteverifyBotVerifier",
    "make_bot_verifier",
    "make_image_sanitizer",
    "strip_image",
    "reencode_image",
    "attachment_headers",
    # privacy (opt-in capture)
    "redact_text",
    "redact_url",
    # routing (site resolution + moderation)
    "sinks_by_origin",
    "Verdict",
    "accept_all",
    "hold_all",
    "make_heuristic_moderator",
    "chain_moderators",
    "release_held",
    "recover_claimed",
    "discard_held",
    # storage
    "make_report_store",
    "make_attachment_store",
    "make_holding_store",
    "ClaimMove",
    "pop_claim_move",
    "rename_claim_move",
    # comment threads + review pages (media with a thread under it)
    "Comment",
    "CommentSubmission",
    "add_comment",
    "list_comments",
    "delete_comment",
    "email_moderator",
    "token_moderator",
    "make_thread_router",
    "ReviewPage",
    "publish_review",
    "review_url",
    "make_review_app",
    # triage (#8)
    "triage",
    "Triage",
    "Severity",
    "find_duplicates",
    "mark_duplicate",
    "FeedbackQueue",
    # assistant-side capture (feedback from inside a conversation)
    "mk_feedback_tool",
    "give_feedback",
    "RecentCalls",
    "FEEDBACK_INSTRUCTIONS",
    "feedback_instructions",
    "reports_of",
    "forget",
    "prune",
    "score_lines",
]


def __getattr__(name):
    """Import a public name from its module on first access (PEP 562)."""
    module = _EXPORTS.get(name)
    if module is None:  # ``heed.sinks`` etc. worked when everything loaded eagerly
        try:
            return import_module(f"heed.{name}")
        except ModuleNotFoundError as exc:
            if exc.name != f"heed.{name}":
                raise
            raise AttributeError(f"module 'heed' has no attribute {name!r}") from None
    value = getattr(import_module(module), name)
    globals()[name] = value  # later lookups skip this function
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
