"""The submission pipeline: a :class:`~heed.base.ReportSubmission` becomes a Report.

``process_submission`` is the framework-free core every surface shares: the web
endpoint (:mod:`heed.ingest`), the review queue (:mod:`heed.queue`) and the assistant
tool (:mod:`heed.connector`). It needs no web framework, so a surface that is not a web
server (an MCP connector, a CLI) can file reports without one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, MutableMapping
from typing import Any, Optional
from urllib.parse import urlsplit

from heed.base import (
    Attachment,
    Environment,
    Identity,
    Report,
    ReportSubmission,
    Status,
    new_report_id,
    utcnow,
)
from heed.config import HeedConfig
from heed.redact import (
    Redactor,
    redact_console,
    redact_network,
    redact_text,
    redact_url,
)
from heed.routing import Moderator, Verdict, accept_all
from heed.security import IMAGE_EXTENSIONS
from heed.sinks.base import Sink, SinkResult

# The web layer's logger name, kept so existing log filters still match.
logger = logging.getLogger("heed.ingest")


def process_submission(
    submission: ReportSubmission,
    sink: Sink,
    *,
    origin: str = "",
    user: Optional[str] = None,
    screenshot: Optional[bytes] = None,
    screenshot_media_type: str = "image/png",
    attachment_store: Optional[MutableMapping] = None,
    config: Optional[HeedConfig] = None,
    id_gen: Callable[[], str] = new_report_id,
    clock: Callable[[], Any] = utcnow,
    moderator: Moderator = accept_all,
    holding_sink: Optional[Sink] = None,
    redactor: Redactor = redact_text,
) -> tuple[Report, SinkResult]:
    """Enrich ``submission`` into a Report, store any screenshot, and route to ``sink``.

    Returns the (report, sink-result) pair. The server owns id/created_at/identity/
    origin/status — never the client. Opt-in capture (console/network) is dropped
    unless enabled in ``config``, and what is kept is passed through ``redactor``
    (personal data and secrets masked, see ``redact.py``) whatever the widget did.
    ``moderator`` decides first: ``hold`` sends the report
    (status ``held``) to ``holding_sink`` instead, ``reject`` drops it (status
    ``declined``).
    """
    config = config or HeedConfig()
    report_id = id_gen()

    light = submission.category.value in config.light_categories
    if light:
        submission = submission.model_copy(
            update={
                "env": Environment(extra=submission.env.extra),
                "console": None,
                "network": None,
            }
        )
        screenshot = None  # nothing would use it, so it is not kept
    attachments: list[Attachment] = []
    if screenshot is not None and attachment_store is not None:
        ext = IMAGE_EXTENSIONS.get(screenshot_media_type, "bin")
        key = f"{report_id}.{ext}"
        attachment_store[key] = screenshot
        attachments.append(
            Attachment(ref=key, size=len(screenshot), media_type=screenshot_media_type)
        )

    try:
        report = _new_report(
            submission,
            report_id,
            attachments,
            origin=origin,
            user=user,
            config=config,
            clock=clock,
            redactor=redactor,
        )
    except Exception:  # nothing will reference the screenshot: don't keep it
        _discard_attachments(attachments, attachment_store)
        raise
    verdict = _moderate(moderator, report)
    if verdict is Verdict.reject:
        _discard_attachments(
            attachments, attachment_store
        )  # a rejected report keeps nothing
        report = report.model_copy(
            update={"status": Status.declined, "attachments": []}
        )
        return report, SinkResult(ok=True, detail="rejected by moderation")
    if verdict is Verdict.hold:
        if holding_sink is None:
            raise ValueError("moderator returned 'hold' but no holding_sink was given")
        report = report.model_copy(update={"status": Status.held})
        sink = holding_sink
    # A sink that raises may already have acted (an issue created, then a timeout on the
    # reply), and the report it made links the screenshot: keep it. One that returns
    # ok=False took nothing, so the screenshot has nothing to belong to.
    result = sink.submit(report)
    if not result.ok:
        _discard_attachments(attachments, attachment_store)
    return report, result


def _new_report(
    submission, report_id, attachments, *, origin, user, config, clock, redactor
) -> Report:
    """The Report for ``submission``. The server owns id, time, identity and origin."""
    console = submission.console if config.accept_console else None
    network = submission.network if config.accept_network else None
    try:
        console = redact_console(console, redactor=redactor) if console else None
        network = redact_network(network, redactor=redactor) if network else None
    except Exception:  # noqa: BLE001 - fail closed: no capture rather than unmasked
        logger.exception("heed: the redactor failed; dropping console/network capture")
        console = network = None
    return Report(
        id=report_id,
        created_at=clock(),
        category=submission.category,
        title=submission.title,
        body=submission.body,
        page_url=_page_url(submission.page_url, config, redactor),
        env=submission.env,
        attachments=attachments,
        console=console,
        network=network,
        identity=Identity(anon_id=submission.anon_id or report_id, user=user),
        origin=origin,
        status=Status.received,
    )


def _page_url(page_url: str, config, redactor) -> str:
    """``page_url`` masked (see ``config.mask_page_url``); drops it on failure."""
    if not page_url or not config.mask_page_url:
        return page_url
    try:
        urlsplit(page_url)  # redact_url would hand an unparseable URL to the redactor
        return redact_url(page_url, redactor=redactor)
    except Exception:  # noqa: BLE001 - an unmaskable URL is dropped, not sent raw
        logger.exception("heed: the redactor failed; dropping page_url")
        return ""


def _discard_attachments(attachments, attachment_store) -> None:
    for attachment in attachments:
        attachment_store.pop(attachment.ref, None)


def _moderate(moderator: Moderator, report: Report) -> Verdict:
    """Run ``moderator``; a crash or an invalid answer holds the report (fail safe)."""
    try:
        return Verdict(moderator(report))
    except Exception:  # noqa: BLE001 - operator code must not 500 the endpoint
        logger.exception("heed: moderator failed; holding report %s", report.id)
        return Verdict.hold
