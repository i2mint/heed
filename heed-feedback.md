> built 2026-12-29 19:42 UTC from 8beccd2 (main) · heed-feedback 0.0.1. Details: build_info.json

# index.html.md

# heed

**Embeddable, no-install, framework-agnostic end-user feedback** — a drop-in widget
that lets *any visitor* of your deployed web app report a bug or request a feature,
with useful context gathered automatically, routed to a pluggable backend (GitHub
Issues first). Works standalone; integrates cleanly with
[`enlace`](https://github.com/i2mint/enlace) as an optional add-on, and never needs an
enlace platform to run. It only reuses enlace’s stdlib-only rate-limit helpers, though
installing heed installs the `enlace` package with its own dependencies (uvicorn, cw).

> **Status: working, before its first release.** The backend, the widget, the sinks,
> the review pages and the assistant tool are here and tested; there is no PyPI release
> yet. The competitive landscape and the design rationale live in
> [`misc/docs/`](misc/docs/). Work is tracked in GitHub
> [issues](https://github.com/i2mint/heed/issues); design decisions in GitHub
> [discussions](https://github.com/i2mint/heed/discussions).

## Why

Developer-side tools (browser extensions, Chrome DevTools MCP, Jam, …) only help
*you*. They can never serve an ordinary end user reporting a problem on your live
site, or asking for a feature. `heed` is the missing piece: a **public, zero-install**
capture-and-report widget plus a small self-hostable backend that *you* own and that
routes wherever you want.

## The shape

- **Widget** — one `<script>` tag injects a Shadow-DOM-isolated custom element; drops
  into React, plain HTML, or server-rendered pages alike. Captures a screenshot, page
  URL, and environment by default; console/network capture is *opt-in* (privacy).
- **Backend** — a mountable FastAPI router (run on its own, or mounted into `enlace`)
  that validates, stores attachments (via `dol`), and dispatches to a **pluggable
  sink**.
- **Sinks** (strategy pattern) — GitHub Issues, a report store, or one sink per category;
  add your own (e-mail, Slack, a database) by implementing `Sink`.
- **Agent hand-off** — an optional MCP server (`py2mcp`) so Claude Code can pull the
  feedback queue and act on reports.

## Design principles

- **Standalone first.** heed never needs an enlace platform: the router mounts in any
  FastAPI app. The one thing it takes from the `enlace` package is `enlace.ratelimit`
  (trusted-proxy client address + limiters, standard library only), so that security
  mechanism has one implementation and one test suite; mounting into enlace stays an
  optional `[enlace]` extra.
- **Privacy by default.** Heavy capture (console, network, session replay) is opt-in;
  PII masking is designed in, not bolted on.
- **Public endpoint = hostile input.** Rate limiting, origin checks, payload caps, and
  bot protection are first-class — the ingest endpoint is unauthenticated by nature.
- **Progressive disclosure.** One script tag works out of the box; everything is
  parametrizable via keyword-only options with smart defaults.

## Install

```bash
pip install "heed-feedback @ git+https://github.com/i2mint/heed"           # core (backend + models)
pip install "heed-feedback[github] @ git+https://github.com/i2mint/heed"   # + GitHub sink
pip install "heed-feedback[mcp] @ git+https://github.com/i2mint/heed"      # + MCP feedback queue and give_feedback tool
pip install "heed-feedback[redis] @ git+https://github.com/i2mint/heed"    # + rate limits shared across workers
pip install "heed-feedback[images] @ git+https://github.com/i2mint/heed"   # + screenshots re-encoded with Pillow
pip install "heed-feedback[gate] @ git+https://github.com/i2mint/heed"     # + passwords and expiry on review pages
```

The distribution is `heed-feedback`, not on PyPI yet (`heed` there is another project); the import package is `heed`.

## Running the ingest endpoint safely

The `POST /report` endpoint is public, so it ships hardened: origin allow-list with CORS, streamed body/field/screenshot caps, strict input validation, per-IP and per-origin rate limits (an origin over its limit sheds load fairly per IP, so a few addresses cannot lock its visitors out), a honeypot field, and an optional Turnstile/hCaptcha gate. Configure it in code or from `HEED_*` environment variables:

```python
from heed import HeedConfig, StoreSink, make_app

config = HeedConfig.from_env()   # e.g. HEED_ALLOWED_ORIGINS=https://myapp.example
app = make_app(StoreSink({}), config=config)
```

For production, set `allowed_origins`, `trusted_proxies` (behind a reverse proxy), `rate_limit_backend="redis"` with `redis_url` (several workers), and `bot_secret` to turn the bot gate on. Embedders also need a Content-Security-Policy that allows the widget: see [`misc/docs/embedding-security.md`](misc/docs/embedding-security.md).

## One inbox for bugs, ideas and questions

The widget’s category picker sets `Report.category`; the sink decides what each category becomes:

```python
from heed import CategorySink, CategoryTreatment, GitHubIssuesSink, github_sink_from_token

issues = github_sink_from_token("myorg/myapp", token)   # bug -> labelled issue with full context;
                                                          # feature/question -> light issue (no env dump)
ideas = github_sink_from_token("myorg/ideas", token, public_label="board")
sink = CategorySink({"feature": ideas}, default=issues)  # or route a category to another sink
```

`GitHubIssuesSink(treatments={Category.feature: CategoryTreatment(("idea",), title_prefix="[idea] ")})` changes labels, title prefix and `detail` (“full” | “light”) per category. For a future public board, sinks that can list their items implement `public_items()`; the GitHub sink returns issues a maintainer labelled `public` as `PublicItem`s (title, category, status from labels or issue state, link, 👍 votes, dates, never the issue body or the reporter; the item’s link opens the issue itself, so keep the tracker public-safe), and for feature and question reports the server also drops the screenshot, console, network and browser details (`HeedConfig.light_categories`). `heed.roadmap(items)` / `heed.changelog(items)` are the two views over them.

## Embedding the widget

The backend serves the widget too, so a site adds one tag:

```html
<script async src="https://feedback.example/heed/widget/heed.js"></script>
```

Options (`data-*` or `heed.init({...})`), the `heed` API, the React wrapper, screenshots and their masking, pinning a build with SRI, events, theming and CSP notes: [`widget/README.md`](widget/README.md).

## Feedback from inside a conversation (MCP connectors)

A person using your MCP connector in Claude says “no, that’s wrong” or “that’s exactly it”. Give the connector one more tool and that becomes a report, with the person’s yes (the `mcp` extra):

```python
from heed.connector import mk_feedback_tool, feedback_instructions
from py2mcp import mk_mcp_server

feedback = mk_feedback_tool(server="my-connector", version="1.2.0")   # reports under ~/.local/share/heed/feedback/my-connector
mcp = mk_mcp_server([*my_tools, feedback], instructions=MY_RULES + feedback_instructions())
```

Or, from `'module:function'` refs, `"heed.connector:give_feedback"`, configured by `HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`.

- **Kinds:** `correction`, `problem`, `praise`, `idea`, `question`. A report is labelled `feedback:<kind>` and `via:assistant` (with `GitHubIssuesSink`, list them in `allowed_report_labels`, or the tracker drops them).
- **Consent per item:** by default the server asks the person itself through their client (MCP elicitation); a client that cannot ask, or a person who does not answer in time, gets a preview instead: the exact text, the name it is sent under, and a `confirm` token, which a second call needs before anything is sent. `consent="none"` sends at once, only what the person asked to pass on; the tool’s description and `feedback_instructions("none")` then say so. A preview’s yes is the assistant’s report of the person’s answer, and the stored text says which kind of yes it got. Previews wait in this process’s memory: with several workers or replicas, pass `pending=` a store they share.
- **Context, kept small:** a connector sees no conversation, only the calls made to it. The report carries the server and its version, the caller from the verified OAuth token (by default only into a store of your own: a sink you pass, such as an issue tracker, gets no name unless `include_caller=True`), the transport session when there is one, and, if the server feeds a `RecentCalls` buffer from its usage logger (`py2mcp.usage.UsageLogger(RecentCalls(), include_args=False)` keeps nothing on disk), the last few tool calls (names and outcomes, never arguments). Text is masked (e-mail addresses, tokens) before the person sees it.
- **Tied to the answer it is about:** when your tools return an id with each answer (a `request_id`), the assistant passes the one the note is about as `about_call`; give `facts=` a function from that id to what the server itself recorded about the answer (the data snapshot, the version of the part that answered), and those facts are stored with the report and listed in the preview. Only the id comes from the assistant, and `about_call_pattern=` (the shape of your ids) drops anything else before the preview. `feedback_tool_from_env(defaults={...}, facts=...)` is the env-configured tool with those code-only options.
- **Same pipeline as the widget:** the report goes through `heed.pipeline.process_submission` into any sink (files by default; `GitHubIssuesSink`, `CategorySink`), with your moderator if you pass `pipeline_options={"moderator": ..., "holding_sink": ...}`, and the queue’s triage and dedup (`heed.mcp`) apply. One caller may send 30 items an hour (`rate_limit=`). Assistant-written text is quoted in the body, so it cannot pose as the report’s own fields.
- **Retention, access, erasure:** the default store deletes reports older than `retention_days` (365) at each send; `reports_of(store, caller)` and `forget(store, caller)` answer a person’s access and erasure requests. A sink you pass (an issue tracker) keeps its own policy, and `forget`/`reports_of` cannot reach it: with `GitHubIssuesSink` on a public repository the person’s words are published, and the preview says so (`destination=` sets that wording).
- **For a monitoring loop:** `HEED_SCORES_SALT=<secret> heed-feedback scores REPORT_DIR` prints one score line per report (JSON lines: `name`, `value` -1/0/+1, `label`, `annotator_kind: HUMAN`, system, version, tool, keyed hashes of the caller and session), never the text. The salt is required: an unkeyed hash of an e-mail is reversible by anyone with a list of names, and whoever holds the key can still re-identify people (pseudonymous, not anonymous).

**Before you deploy** (facts, not legal advice). These reports hold a person’s name (their sign-in e-mail) and their words, so the GDPR applies. The organisation whose people use the connector, which decides why feedback is collected, is the controller. Whoever hosts it for them is usually their processor, under a data processing agreement, and becomes a controller for any use of its own, such as improving a product across clients, so keep that to aggregates. The controller needs a line in its record of processing, a short notice the users see before they use the tool, a retention period, and a way to answer access and erasure requests (above). The person’s yes on each item is a safeguard, not the legal basis: at work consent is rarely freely given, so the basis is usually legitimate interest, and the dialog is best not called “consent”. A note a person writes and chooses to send is, on the better reading, not monitoring; a per-person trail of tool calls, or full conversation logs joined to a person, can be, and in France that needs the works council (CSE) consulted and staff informed before it starts. Where named feedback is not needed, set `include_caller=False`.

## Review pages: media with a comment thread under it

Publish a video, audio takes or images and get a link; whoever has it watches, reads the comments and adds their own (a name per comment, optionally pinned to a moment in the media), without an account:

```bash
heed-feedback review publish cut1.mp4 --title "Cut 1" --note-file notes.md   # prints the link
heed-feedback review publish cut2.mp4 --to <page-id>                          # a new cut, same link and thread
heed-feedback review comments <page-id> --json                                # read the feedback back
heed-feedback review publish cut2.mp4 --to <page-id> --password-file pw.txt --expires 7d   # gate it (the gate extra)
heed-feedback review revoke <page-id>                                          # end the link for everyone
```

A link sent to a client can carry a password, an expiry and a revoke (`heed.review_access`, on [caplinks](https://github.com/i2mint/caplinks); the `gate` extra): the page answers 401 until unlocked with the password (a cookie; wrong tries limited per client and per page), 410 once expired, 404 once revoked, and pages without any of it stay open as before. The link is a capability (128 random bits in the URL fragment); the thread endpoint is rate-limited, capped and honeypotted. Serve it with `make_review_app(rootdir, is_moderator=email_moderator([...]))`, or `heed-feedback review serve`. On an origin shared with other apps, a login is ambient authority (any script there acts as the owner), so require a typed-in secret instead: `is_moderator=token_moderator(secret, also=email_moderator([...]))` (`heed-feedback review serve --moderator-token-env VAR`); the review page’s *Moderate* button asks for it and keeps it in memory only. A dedicated origin (e.g. `review.<domain>`) is the stronger fix and is a deployment decision. The reusable part is `heed.threads` (a hardened comment thread per key, `make_thread_router`); `heed.review` is one consumer of it. Agents: the shipped skill `heed/data/skills/heed-review`. Rationale: [`misc/docs/adr/0001-review-pages-and-comment-threads-live-in-heed.md`](misc/docs/adr/0001-review-pages-and-comment-threads-live-in-heed.md).

## Documents

- [`misc/docs/research-report.md`](misc/docs/research-report.md) — the competitive
  landscape: what to reuse / steal / avoid, design patterns, and gotchas (deep
  research with adversarial verification).
- [`misc/docs/design.md`](misc/docs/design.md) — architecture, the data model, the
  sink interface, and the spectrum of approaches with pros/cons.
- [`misc/docs/embedding-security.md`](misc/docs/embedding-security.md) — hardening knobs for operators and CSP guidance for sites that embed the widget.

---

*Author: Thor Whalen. License: Apache-2.0.*


# api.html.md

# API reference

| [`heed`](_autosummary/heed.html.md#module-heed)   | heed — embeddable, no-install, framework-agnostic end-user feedback.   |
|---------------------------------------------------------------------|------------------------------------------------------------------------|


# _autosummary/heed.html.md

# heed

heed — embeddable, no-install, framework-agnostic end-user feedback.

`heed` lets any visitor of a deployed web app report a bug or request a feature, with
useful context gathered automatically, routed to a pluggable backend (GitHub Issues
first). It works standalone and integrates with `enlace` as an optional add-on; the
only part of enlace it uses is the stdlib-only `enlace.ratelimit` (trusted-proxy
client address and limiters), shared so the mechanism is implemented once.

Phase 1 ships the backend core and the embeddable widget (`widget/`, served by
[`make_widget_router()`](_autosummary/heed.html.md#heed.make_widget_router)). The competitive
landscape and design rationale live in `misc/docs/`.

Public API (Phase 1):
: Models    Report, ReportSubmission, Identity, Environment, Category, Status,
  : Attachment, LogEntry, NetEntry
  <br/>
  Sinks     Sink, BaseSink, SinkResult, StoreSink, GitHubIssuesSink,
  : github_sink_from_token
  <br/>
  Backend   process_submission, make_router, make_app, HeedConfig
  Hardening RateLimiter, InMemoryRateLimiter, RedisRateLimiter, make_rate_limiter,
  <br/>
  > BotVerifier, SiteverifyBotVerifier, make_bot_verifier,
  > make_image_sanitizer, strip_image, reencode_image, attachment_headers
  > (see misc/docs/embedding-security.md)
  <br/>
  Privacy   redact_text, redact_url (masking of opt-in console/network capture)
  Routing   sinks_by_origin, Verdict, accept_all, hold_all,
  <br/>
  > make_heuristic_moderator, chain_moderators, release_held,
  > recover_claimed, discard_held
  <br/>
  Storage   make_report_store, make_holding_store, make_attachment_store,
  : ClaimMove, pop_claim_move, rename_claim_move (atomic claims, #24)
  <br/>
  Serving   make_attachment_router, make_attachment_app, AttachmentSigner,
  : screenshot_url_resolver (a separate origin for screenshots, #19)
  <br/>
  Widget    make_widget_router (serves the built embeddable widget),
  : widget_contract (what the widget sends; SSOT for widget/)
  <br/>
  Threads   Comment, CommentSubmission, add_comment, list_comments,
  : delete_comment, email_moderator, token_moderator,
    make_thread_router (a public, persistent comment thread per key)
  <br/>
  Review    ReviewPage, publish_review, review_url, make_review_app (media + a
  : thread under it, behind a capability link; CLI `heed-feedback review`)
  <br/>
  Triage    triage, Triage, Severity (a proposal per report: injected LLM,
  : fenced and whitelisted, or keyword rules without one);
    find_duplicates, mark_duplicate (retrieval + optional confirmation;
    marking is explicit, never a silent merge); FeedbackQueue (list / get /
    triage / dedup / create / close; `heed.mcp` serves it over MCP)
  <br/>
  Assistant mk_feedback_tool, give_feedback, RecentCalls, FEEDBACK_INSTRUCTIONS,
  : feedback_instructions, reports_of, forget, prune
    (feedback from inside a conversation: a tool any FastMCP / py2mcp
    connector adds, with consent per item, see `heed.connector`);
    score_lines (feedback as score lines for a monitoring loop)

Names are imported on first use (PEP 562), so `import heed.connector` or
`import heed.base` does not load the web server stack.

### Example

```pycon
>>> from heed import StoreSink, ReportSubmission, process_submission
>>> store = {}
>>> report, result = process_submission(
...     ReportSubmission(title="Login button does nothing"), StoreSink(store)
... )
>>> result.ok and report.id in store
True
```

### Functions

| [`make_attachment_app`](_autosummary/heed.html.md#heed.make_attachment_app)(attachment_store, ...)         | A standalone app serving only the attachment route (no docs, no OpenAPI): run it on the dedicated attachment origin.                                                                                                                                                                                 |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_attachment_router`](_autosummary/heed.html.md#heed.make_attachment_router)(attachment_store, \*)       | A router serving `GET {path}/{ref}` from `attachment_store`, read-only.                                                                                                                                                                                                                              |
| [`make_widget_router`](_autosummary/heed.html.md#heed.make_widget_router)(\*[, asset_dir])                | A router serving the built widget at `GET /widget/{name}`.                                                                                                                                                                                                                                           |
| [`widget_contract`](_autosummary/heed.html.md#heed.widget_contract)([config])                          | What the widget sends and the limits it must respect (from heed's SSOT).                                                                                                                                                                                                                             |
| [`screenshot_url_resolver`](_autosummary/heed.html.md#heed.screenshot_url_resolver)(base_url, signer, \*)      | A `GitHubIssuesSink(screenshot_url=...)` callable: the report's first image attachment as a (signed) URL under `base_url`, or None.                                                                                                                                                                  |
| [`new_report_id`](_autosummary/heed.html.md#heed.new_report_id)()                                    | Return a fresh opaque report id (uuid4 hex).                                                                                                                                                                                                                                                         |
| [`github_sink_from_token`](_autosummary/heed.html.md#heed.github_sink_from_token)(repo, token, \*\*kwargs)    | Build a GitHubIssuesSink that creates issues in `repo` ('owner/name').                                                                                                                                                                                                                               |
| [`roadmap`](_autosummary/heed.html.md#heed.roadmap)(items)                                     | Items still to come, started first; most-voted first within each stage.                                                                                                                                                                                                                              |
| [`changelog`](_autosummary/heed.html.md#heed.changelog)(items)                                   | Shipped items, newest first (undated ones last).                                                                                                                                                                                                                                                     |
| [`process_submission`](_autosummary/heed.html.md#heed.process_submission)(submission, sink, \*[, ...])    | Enrich `submission` into a Report, store any screenshot, and route to `sink`.                                                                                                                                                                                                                        |
| [`make_router`](_autosummary/heed.html.md#heed.make_router)(sink, \*[, config, ...])               | Build a FastAPI APIRouter exposing `POST /report` (and its CORS preflight).                                                                                                                                                                                                                          |
| [`make_app`](_autosummary/heed.html.md#heed.make_app)(sink, \*[, config, ...])                  | A standalone FastAPI app serving the heed router under `prefix`.                                                                                                                                                                                                                                     |
| [`make_rate_limiter`](_autosummary/heed.html.md#heed.make_rate_limiter)([backend, window_seconds, ...])  | Build a limiter from the `rate_limiter_backends` registry by name.                                                                                                                                                                                                                                   |
| [`make_bot_verifier`](_autosummary/heed.html.md#heed.make_bot_verifier)(provider, secret, \*\*kwargs)    | Return a verifier, or `None` (gate off) when no secret is configured.                                                                                                                                                                                                                                |
| [`make_image_sanitizer`](_autosummary/heed.html.md#heed.make_image_sanitizer)([name, max_pixels, ...])      | Build a sanitizer from the `image_sanitizers` registry by name.                                                                                                                                                                                                                                      |
| [`strip_image`](_autosummary/heed.html.md#heed.strip_image)(data, media_type)                      | Keep only what renders the image; truncate at its end.                                                                                                                                                                                                                                               |
| [`reencode_image`](_autosummary/heed.html.md#heed.reencode_image)(data, media_type, \*[, max_pixels]) | Strip `data`, then decode it and save its first frame afresh, same format.                                                                                                                                                                                                                           |
| [`attachment_headers`](_autosummary/heed.html.md#heed.attachment_headers)(media_type, \*[, ...])          | Headers for serving a stored screenshot (issue #15).                                                                                                                                                                                                                                                 |
| [`redact_text`](_autosummary/heed.html.md#heed.redact_text)(text)                                  | Replace personal data and secrets in `text` by placeholders.                                                                                                                                                                                                                                         |
| [`redact_url`](_autosummary/heed.html.md#heed.redact_url)(url, \*[, redactor])                    | `url` without credentials, fragment or query values (keys are kept).                                                                                                                                                                                                                                 |
| [`sinks_by_origin`](_autosummary/heed.html.md#heed.sinks_by_origin)(sinks, \*[, default])              | A resolver from an `{origin: sink}` mapping (origins compared normalized).                                                                                                                                                                                                                           |
| [`accept_all`](_autosummary/heed.html.md#heed.accept_all)(report)                                 | The default moderator: everything goes straight to the sink.                                                                                                                                                                                                                                         |
| [`hold_all`](_autosummary/heed.html.md#heed.hold_all)(report)                                   | Full pre-moderation: every report waits for a human.                                                                                                                                                                                                                                                 |
| [`make_heuristic_moderator`](_autosummary/heed.html.md#heed.make_heuristic_moderator)(\*[, max_links, ...])     | Hold reports with more than `max_links` links or any of `blocked_terms`.                                                                                                                                                                                                                             |
| [`chain_moderators`](_autosummary/heed.html.md#heed.chain_moderators)(\*moderators)                     | Combine moderators; the most severe verdict wins (reject > hold > accept).                                                                                                                                                                                                                           |
| [`release_held`](_autosummary/heed.html.md#heed.release_held)(report_id, \*, holding_store[, ...])  | Release a held report: route it on and remove it from holding.                                                                                                                                                                                                                                       |
| [`recover_claimed`](_autosummary/heed.html.md#heed.recover_claimed)(\*, holding_store[, ...])          | Return every claimed report to holding, and the ids returned.                                                                                                                                                                                                                                        |
| [`discard_held`](_autosummary/heed.html.md#heed.discard_held)(report_id, \*, holding_store[, ...])  | Delete a held report for good, with its attachments (e.g. a screenshot).                                                                                                                                                                                                                             |
| [`make_report_store`](_autosummary/heed.html.md#heed.make_report_store)([rootdir, delete_func])          | A text store for report JSON.                                                                                                                                                                                                                                                                        |
| [`make_attachment_store`](_autosummary/heed.html.md#heed.make_attachment_store)([rootdir, ...])              | A bytes store for attachments.                                                                                                                                                                                                                                                                       |
| [`make_holding_store`](_autosummary/heed.html.md#heed.make_holding_store)([rootdir, delete_func])         | A report store for held reports, with a dedicated claims store beside it.                                                                                                                                                                                                                            |
| [`pop_claim_move`](_autosummary/heed.html.md#heed.pop_claim_move)(holding_store, report_id, ...)      | The atomic claim move for in-process stores: `dict.pop` is atomic, so of two threads releasing one report only one gets it.                                                                                                                                                                          |
| [`rename_claim_move`](_autosummary/heed.html.md#heed.rename_claim_move)(holding_store, report_id, ...)   | The atomic claim move for file stores (`dol` `Files`/`TextFiles`) on one filesystem: `os.rename`, so of two processes releasing one report only one gets it.                                                                                                                                         |
| [`add_comment`](_autosummary/heed.html.md#heed.add_comment)(store, thread, submission, \*[, ...])  | Store `submission` in `thread`'s `store`; return the stored comment.                                                                                                                                                                                                                                 |
| [`list_comments`](_autosummary/heed.html.md#heed.list_comments)(store)                               | A thread's comments, oldest first.                                                                                                                                                                                                                                                                   |
| [`delete_comment`](_autosummary/heed.html.md#heed.delete_comment)(store, comment_id)                  | Delete one comment; `False` if there was none (or the id is invalid).                                                                                                                                                                                                                                |
| [`email_moderator`](_autosummary/heed.html.md#heed.email_moderator)(emails)                            | A moderator check passing requests whose authenticated email is in `emails`.                                                                                                                                                                                                                         |
| [`token_moderator`](_autosummary/heed.html.md#heed.token_moderator)(token, \*[, also])                 | A moderator check that needs a secret the owner types in, not a login.                                                                                                                                                                                                                               |
| [`make_thread_router`](_autosummary/heed.html.md#heed.make_thread_router)([threads, thread_exists, ...])  | The HTTP surface of comment threads (`threads`: thread id -> its store).                                                                                                                                                                                                                             |
| [`publish_review`](_autosummary/heed.html.md#heed.publish_review)(media, \*[, title, note, ...])      | Publish `media` as a new review page (or add it to page `to`).                                                                                                                                                                                                                                       |
| [`review_url`](_autosummary/heed.html.md#heed.review_url)(page_id[, base_url])                    | The shareable link of a page: the base URL with the id as its fragment.                                                                                                                                                                                                                              |
| [`make_review_app`](_autosummary/heed.html.md#heed.make_review_app)([rootdir, is_moderator, ...])      | The review API (and, with `serve_shell`, the page at `/`).                                                                                                                                                                                                                                           |
| [`triage`](_autosummary/heed.html.md#heed.triage)(report, \*[, llm, labels])                  | Propose a triage for `report`: by `llm` when given, else by keywords.                                                                                                                                                                                                                                |
| [`find_duplicates`](_autosummary/heed.html.md#heed.find_duplicates)(report, candidates, \*[, k, ...])  | Likely duplicates of `report` among `candidates`, best first.                                                                                                                                                                                                                                        |
| [`mark_duplicate`](_autosummary/heed.html.md#heed.mark_duplicate)(store, report_id, \*, of)           | Record that stored report `report_id` duplicates `of` (both must exist).                                                                                                                                                                                                                             |
| [`mk_feedback_tool`](_autosummary/heed.html.md#heed.mk_feedback_tool)([sink, version, consent, ...])    | A `give_feedback` tool for an MCP server, as an async function.                                                                                                                                                                                                                                      |
| [`give_feedback`](_autosummary/heed.html.md#heed.give_feedback)([kind, summary, ...])                | The tool for `'module:function'` refs (`"heed.connector:give_feedback"`), configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`). |
| [`feedback_instructions`](_autosummary/heed.html.md#heed.feedback_instructions)([consent])                   | Lines for the connector's `instructions`: when to offer the tool, and how.                                                                                                                                                                                                                           |
| [`reports_of`](_autosummary/heed.html.md#heed.reports_of)(store, caller)                          | Every report filed under `caller` (an access request), as JSON-ready dicts.                                                                                                                                                                                                                          |
| [`forget`](_autosummary/heed.html.md#heed.forget)(store, caller)                              | Delete every report filed under `caller` (an erasure request); the count.                                                                                                                                                                                                                            |
| [`prune`](_autosummary/heed.html.md#heed.prune)(store, \*, older_than_days[, now])           | Delete reports created more than `older_than_days` ago; the count.                                                                                                                                                                                                                                   |
| [`score_lines`](_autosummary/heed.html.md#heed.score_lines)(reports, \*[, salt, assistant_only])   | Score lines for `reports`, oldest first.                                                                                                                                                                                                                                                             |

### Classes

| [`AttachmentSigner`](_autosummary/heed.html.md#heed.AttachmentSigner)(key, \*[, previous_keys, ...])   | Mint and check signed attachment URLs (HMAC-SHA256 over the ref and expiry).   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`Report`](_autosummary/heed.html.md#heed.Report)(\*[, id, created_at, category, body, ...]) | A server-enriched report — the unit a sink receives.                           |
| [`ReportSubmission`](_autosummary/heed.html.md#heed.ReportSubmission)(\*[, category, body, ...])       | The (untrusted) payload a widget POSTs; server fields are assigned later.      |
| [`Identity`](_autosummary/heed.html.md#heed.Identity)(\*, anon_id[, user])                     | Who submitted the report — anonymous by default.                               |
| [`Environment`](_autosummary/heed.html.md#heed.Environment)(\*[, user_agent, browser, os, ...])   | Client environment captured by default (no PII beyond the user agent).         |
| [`Category`](_autosummary/heed.html.md#heed.Category)(\*values)                                | What kind of feedback a report is.                                             |
| [`Status`](_autosummary/heed.html.md#heed.Status)(\*values)                                  | Lifecycle of a report (flattened; see misc/docs/design.md for the full map).   |
| [`Attachment`](_autosummary/heed.html.md#heed.Attachment)(\*[, kind, media_type, size])          | A stored binary artifact (e.g. a screenshot), referenced by store key.         |
| [`LogEntry`](_autosummary/heed.html.md#heed.LogEntry)(\*, level, message[, at, source])        | One captured console entry (opt-in capture only).                              |
| [`NetEntry`](_autosummary/heed.html.md#heed.NetEntry)(\*, method, url[, status, ...])          | One captured network entry (opt-in; metadata only, never bodies).              |
| [`Sink`](_autosummary/heed.html.md#heed.Sink)(\*args, \*\*kwargs)                          | Anything that can receive a report.                                            |
| [`BaseSink`](_autosummary/heed.html.md#heed.BaseSink)()                                        | Convenience base giving no-op defaults for the optional sink methods.          |
| [`SinkResult`](_autosummary/heed.html.md#heed.SinkResult)(\*, ok[, external_ref, url, ...])      | Outcome of routing a report to a sink.                                         |
| [`StoreSink`](_autosummary/heed.html.md#heed.StoreSink)(store)                                  | Persist each report as JSON into a dol-style store keyed by report id.         |
| [`GitHubIssuesSink`](_autosummary/heed.html.md#heed.GitHubIssuesSink)(create_issue, \*[, ...])         | Route a report to a GitHub issue via an injected `create_issue` callable.      |
| [`CategorySink`](_autosummary/heed.html.md#heed.CategorySink)(sinks, \*, default)                  | Route by `report.category`; unlisted categories go to `default`.               |
| [`CategoryTreatment`](_autosummary/heed.html.md#heed.CategoryTreatment)([labels, title_prefix, detail]) | What one category of report becomes as a GitHub issue.                         |
| [`PublicItem`](_autosummary/heed.html.md#heed.PublicItem)(\*, ref, title[, category, ...])       | One board entry: the public projection of a stored report.                     |
| [`HeedConfig`](_autosummary/heed.html.md#heed.HeedConfig)(\*[, allowed_origins, ...])            | Knobs for the ingest endpoint.                                                 |
| [`RateLimiter`](_autosummary/heed.html.md#heed.RateLimiter)(\*args, \*\*kwargs)                   | Decide whether a request keyed by `key` (e.g. client IP) is allowed now.       |
| [`InMemoryRateLimiter`](_autosummary/heed.html.md#heed.InMemoryRateLimiter)(\*[, max_per_window, ...])    | Sliding-window, in-memory limiter.                                             |
| [`RedisRateLimiter`](_autosummary/heed.html.md#heed.RedisRateLimiter)(client, \*[, ...])               | Fixed-window limiter in Redis — one count shared by every worker and host.     |
| [`BotVerifier`](_autosummary/heed.html.md#heed.BotVerifier)(\*args, \*\*kwargs)                   | Verify a human-challenge token server-side; True means "looks human".          |
| [`SiteverifyBotVerifier`](_autosummary/heed.html.md#heed.SiteverifyBotVerifier)(secret, \*[, ...])          | Turnstile / hCaptcha verification (both speak the same siteverify protocol).   |
| [`Verdict`](_autosummary/heed.html.md#heed.Verdict)(\*values)                                 | A moderator's decision about one report.                                       |
| [`Comment`](_autosummary/heed.html.md#heed.Comment)(\*, author, body[, at_ms, media, ...])    | A stored comment: the submission plus a server-assigned id, time and role.     |
| [`CommentSubmission`](_autosummary/heed.html.md#heed.CommentSubmission)(\*, author, body[, at_ms, ...]) | What a visitor may send: a name, a comment, and optionally a media position.   |
| [`ReviewPage`](_autosummary/heed.html.md#heed.ReviewPage)(\*, id, title[, note, media, ...])     | A published review page (its comments live beside it, in the thread store).    |
| [`Triage`](_autosummary/heed.html.md#heed.Triage)(\*, category[, labels, severity, ...])     | A triage proposal for one report (a suggestion, never applied silently).       |
| [`Severity`](_autosummary/heed.html.md#heed.Severity)(\*values)                                | How bad a report is, as triage sees it.                                        |
| [`FeedbackQueue`](_autosummary/heed.html.md#heed.FeedbackQueue)(store, \*[, llm, confirm])          | The queue's core operations over a report store.                               |
| [`RecentCalls`](_autosummary/heed.html.md#heed.RecentCalls)(\*[, per_key, max_keys])              | The last tool calls per MCP session and per caller, in memory only.            |

### *class* heed.Attachment(`*`, kind='screenshot', media_type='image/png', ref, size=None)

Bases: `BaseModel`

A stored binary artifact (e.g. a screenshot), referenced by store key.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.AttachmentSigner(key, \*, previous_keys=(), ttl_seconds=None, clock=<built-in function time>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Mint and check signed attachment URLs (HMAC-SHA256 over the ref and expiry).

`ttl_seconds=None` (the default) signs URLs that never expire: a GitHub issue
keeps showing its screenshot, and access is revoked by deleting the attachment or
rotating the key. A ttl makes URLs expire, which suits links handed to people rather
than embedded in issues. `previous_keys` still verify (never sign), for rotation.

```pycon
>>> s = AttachmentSigner("k" * 32, ttl_seconds=60, clock=lambda: 1000)
>>> q = s.sign("ab.png")
>>> q["exp"], s.verify("ab.png", **q), s.verify("other.png", **q)
('1060', True, False)
>>> later = AttachmentSigner("k" * 32, ttl_seconds=60, clock=lambda: 2000)
>>> later.verify("ab.png", **q)
False
```

#### *classmethod* from_config(config, \*\*kwargs)

The signer `config` describes, or None if it has no signing key.

* **Return type:**
  [`AttachmentSigner`](_autosummary/heed.serving.html.md#heed.serving.AttachmentSigner) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### sign(ref)

The query parameters authorising `ref`: `sig`, and `exp` with a ttl.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### url(base_url, ref)

`{base_url}/{ref}?...`: the signed URL of `ref` under `base_url`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### verify(ref, `*`, sig=None, exp=None)

Whether `sig` (and `exp`, if any) authorise `ref` right now.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *class* heed.BaseSink

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Convenience base giving no-op defaults for the optional sink methods.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### public_items(`*`, category=None)

The items a public board may show (default: none; see [`heed.board`](_autosummary/heed.board.html.md#module-heed.board)).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### *class* heed.BotVerifier(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Verify a human-challenge token server-side; True means “looks human”.

### *class* heed.Category(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

What kind of feedback a report is.

### *class* heed.CategorySink(sinks, `*`, default)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route by `report.category`; unlisted categories go to `default`.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### is_composite_sink *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[[bool](https://docs.python.org/3/builtins/functions.html#bool)]* *= True*

Marks a sink that holds other sinks, so code walking a sink tree (the
held-report release guard) does not mistake any sink with a `sinks` method.

#### public_items(`*`, category=None)

Every distinct member sink’s public items (a shared link once).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### sink_for(category)

The sink that receives reports of `category`.

* **Return type:**
  [`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)

#### sinks()

Every distinct member sink, including the default.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]

### *class* heed.CategoryTreatment(labels=None, title_prefix='', detail=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one category of report becomes as a GitHub issue.

`detail="light"` is the feature-request intake: the idea and who asked, without
the browser/console/network dump or a screenshot, which say nothing about a wish.

### *class* heed.Comment(`*`, author, body, at_ms=None, media=None, id, thread, created_at, moderator=False)

Bases: [`CommentSubmission`](_autosummary/heed.threads.html.md#heed.threads.CommentSubmission)

A stored comment: the submission plus a server-assigned id, time and role.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### moderator *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

the page marks it, so a name cannot pass
for the owner’s.

* **Type:**
  Posted by a moderator (the owner)

### *class* heed.CommentSubmission(`*`, author, body, at_ms=None, media=None)

Bases: `BaseModel`

What a visitor may send: a name, a comment, and optionally a media position.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.Environment(\*, user_agent=None, browser=None, os=None, viewport=None, locale=None, device_pixel_ratio=None, extra=<factory>)

Bases: `BaseModel`

Client environment captured by default (no PII beyond the user agent).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.FeedbackQueue(store, `*`, llm=None, confirm=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The queue’s core operations over a report store.

* **Parameters:**
  * **store** ([`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – `report id -> report JSON` (a StoreSink’s store).
  * **llm** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – for [`triage()`](_autosummary/heed.html.md#heed.triage) (`prompt -> text`); keyword rules without it.
  * **confirm** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report), [`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`float`](https://docs.python.org/3/builtins/functions.html#float)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – the dedup judge for [`duplicates()`](_autosummary/heed.html.md#heed.FeedbackQueue.duplicates) (optional).

#### close(report_id, `*`, status='completed', duplicate_of=None)

Close a report: `completed`, `declined` or `duplicate` (of another).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### create(title, `*`, body='', category='bug')

File a report through the widget’s own submission path.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### duplicates(report_id, `*`, k=5)

Likely duplicates of a stored report (nothing is marked).

* **Return type:**
  [`list`](_autosummary/heed.html.md#heed.FeedbackQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### get(report_id)

One report in full (JSON-ready).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### list(`*`, status=None, category=None, limit=50)

Reports, newest first, optionally of one `status` and `category`.

* **Return type:**
  [`list`](_autosummary/heed.html.md#heed.FeedbackQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### tools()

The operations as named functions (the MCP tools, one per operation).

* **Return type:**
  [`list`](_autosummary/heed.html.md#heed.FeedbackQueue.list)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### triage(report_id, `*`, apply=False)

A triage proposal; with `apply`, its category and labels are recorded and
the status becomes `triaged` (a report past triage is left as it is).
`applied` in the answer says whether it was recorded.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### *class* heed.GitHubIssuesSink(create_issue, \*, label_map=None, screenshot_url=None, treatments=None, list_issues=None, public_label='public', status_labels=None, allowed_report_labels=(), max_creates_per_minute=60, max_creates_per_hour=400, clock=<built-in function monotonic>, throttle=None)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route a report to a GitHub issue via an injected `create_issue` callable.

`treatments` says, per category, the labels, a title prefix and how much context
the issue carries (`label_map` is the older labels-only spelling and still wins
for labels). With `list_issues` it can also read its issues back as a board’s
[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem) entries: only those carrying `public_label`, with
status from `status_labels` (or the issue’s closed state) and votes from the 👍
reactions.

#### public_items(`*`, category=None)

The board’s items: issues labelled `public_label`, as [`PublicItem`](_autosummary/heed.html.md#heed.PublicItem).

Empty without `list_issues`. Only title, category, status, link, votes and
dates leave the sink: never an issue body (which holds the reporter’s
environment and identity).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### treatment(category)

The treatment applied to reports of `category`.

* **Return type:**
  [`CategoryTreatment`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.CategoryTreatment)

### *class* heed.HeedConfig(\*, allowed_origins=None, handle_cors=True, cors_allow_credentials=False, cors_max_age_seconds=600, max_body_bytes=6000000, max_screenshot_bytes=5000000, screenshot_sanitizer='auto', max_screenshot_pixels=8500000, max_concurrent_reencodes=2, reencode_busy_wait_seconds=2.0, reencode_retry_after_seconds=5, max_field_bytes=100000, max_form_fields=16, rate_limit_per_minute=30, origin_rate_limit_per_minute=600, origin_fair_share_per_minute=2, origin_fair_share_ipv6_prefix=56, origin_hard_limit_per_minute=6000, rate_limit_window_seconds=60.0, rate_limit_backend='memory', redis_url=None, redis_socket_timeout_seconds=0.5, rate_limit_max_keys=100000, trusted_proxies=list(), ipv6_rate_limit_prefix=64, limiter_threads=16, bot_verify_threads=8, reencode_threads=4, delivery_threads=8, bot_gate=None, bot_secret=None, bot_expected_hostnames=None, bot_token_field='bot_token', honeypot_field='hp_website', attachment_signing_key=None, attachment_url_ttl_seconds=None, attachment_previous_keys=list(), attachment_hosts=None, attachment_cache_control=None, accept_console=False, accept_network=False, mask_page_url=True, light_categories=<factory>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Knobs for the ingest endpoint. All optional with sensible defaults.

#### *property* bot_gate_enabled *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

True when a bot-gate secret is configured.

#### *classmethod* from_env(environ=None, \*\*overrides)

Build a config from `HEED_<FIELD>` variables, then apply `overrides`.

Lists are comma-separated; booleans accept 1/true/yes/on; `none` unsets an
optional knob (e.g. `HEED_ORIGIN_RATE_LIMIT_PER_MINUTE=none`).

```pycon
>>> cfg = HeedConfig.from_env(
...     {"HEED_ALLOWED_ORIGINS": "https://a.example, https://b.example",
...      "HEED_RATE_LIMIT_PER_MINUTE": "10"}
... )
>>> cfg.allowed_origins, cfg.rate_limit_per_minute
(['https://a.example', 'https://b.example'], 10)
```

* **Return type:**
  [`HeedConfig`](_autosummary/heed.config.html.md#heed.config.HeedConfig)

### *class* heed.Identity(`*`, anon_id, user=None)

Bases: `BaseModel`

Who submitted the report — anonymous by default.

`anon_id` is an opaque random id (the default). `user` is set only when an
authenticated session is present (e.g. via enlace_auth). The client IP is NEVER
stored here — it is used transiently for rate limiting only.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.InMemoryRateLimiter(\*, max_per_window=30, window_seconds=60.0, max_keys=100000, clock=<built-in function monotonic>)

Bases: `_WindowKnobs`, `SlidingWindowLimiter`

Sliding-window, in-memory limiter. Per process — NOT shared across workers.

Fine for a single-worker deployment; with several workers each one counts alone,
so the effective limit is multiplied. Use [`RedisRateLimiter`](_autosummary/heed.html.md#heed.RedisRateLimiter) there. The
number of tracked keys is bounded (`max_keys`, least-recently-seen evicted) so a
flood of distinct keys cannot exhaust memory.

### *class* heed.LogEntry(`*`, level, message, at=None, source=None)

Bases: `BaseModel`

One captured console entry (opt-in capture only).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.NetEntry(`*`, method, url, status=None, duration_ms=None, ok=None)

Bases: `BaseModel`

One captured network entry (opt-in; metadata only, never bodies).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.PublicItem(`*`, ref, title, category=Category.feature, status=Status.received, url=None, votes=0, created_at=None, closed_at=None)

Bases: `BaseModel`

One board entry: the public projection of a stored report.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.RateLimiter(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Decide whether a request keyed by `key` (e.g. client IP) is allowed now.

### *class* heed.RecentCalls(`*`, per_key=20, max_keys=1000)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The last tool calls per MCP session and per caller, in memory only.

A sink for `py2mcp.usage.UsageLogger` records (any callable taking a dict).
Keeps the tool name, outcome, latency and counts; never arguments, results or
error text. `UsageLogger(RecentCalls(), name=..., include_args=False)` writes
nothing to disk at all; to keep a usage log too, give the logger a sink that calls
both. (extraction candidate: py2mcp, beside `usage.py`.)

```pycon
>>> recent = RecentCalls(per_key=2)
>>> for tool in ("a", "b", "c"):
...     recent({"event": "tool_call", "session": "s1", "tool": tool,
...             "args": {"secret": 1}, "outcome": "ok"})
>>> [c["tool"] for c in recent.recent(session="s1")]
['b', 'c']
>>> "args" in recent.recent(session="s1")[0]
False
```

#### recent(`*`, session=None, caller=None, limit=8, exclude=())

The last `limit` calls of `session` (else `caller`), oldest first.

Each call carries `"by"`: `"session"` or `"caller"`, the key it was
found under (calls found by caller may come from another conversation).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### *class* heed.RedisRateLimiter(client, \*, max_per_window=30, window_seconds=60.0, namespace='heed:rl', fallback=None, max_keys=100000, clock=<built-in function time>)

Bases: `_WindowKnobs`, `RedisLimiter`

Fixed-window limiter in Redis — one count shared by every worker and host.

`client` is any redis-py compatible client (injected; tests use a fake). When
Redis errors, the request is decided by `fallback` (a per-process in-memory
limiter by default), so an outage degrades protection instead of either dropping
all feedback or removing the limit. `from_url()` builds the client from a
`redis://` URL (needs the `[redis]` extra).

After a Redis error the fallback alone decides for `retry_seconds` (5 s by
default) before Redis is tried again, so a hung Redis costs one socket timeout
per interval, not one per request; one warning per outage is logged, on the
`enlace.ratelimit` logger. An `allow`-only `fallback` is wrapped to answer
`acquire` too, so `.fallback` is then that wrapper (its `.limiter` is
yours). Counters are named `{namespace}:{window}:{key}:{window number}`.

#### install_hint *= 'pip install "heed-feedback[redis] @ git+https://github.com/i2mint/heed"'*

Shown when the optional `redis` client is not installed.

### *class* heed.Report(\*, id=<factory>, created_at=<factory>, category=Category.bug, title, body='', page_url='', env=<factory>, attachments=<factory>, console=None, network=None, identity, origin='', status=Status.received, labels=<factory>, extra=<factory>)

Bases: `BaseModel`

A server-enriched report — the unit a sink receives.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.ReportSubmission(\*, category=Category.bug, title, body='', page_url='', env=<factory>, console=None, network=None, anon_id=None)

Bases: `BaseModel`

The (untrusted) payload a widget POSTs; server fields are assigned later.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.ReviewPage(\*, id, title, note=None, media=<factory>, created_at, updated_at=None)

Bases: `BaseModel`

A published review page (its comments live beside it, in the thread store).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.Severity(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

How bad a report is, as triage sees it.

### *class* heed.Sink(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Anything that can receive a report. `submit` is the only required method.

### *class* heed.SinkResult(`*`, ok, external_ref=None, url=None, detail=None, retry_after=None)

Bases: `BaseModel`

Outcome of routing a report to a sink.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### retry_after *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Set with `ok=False` when the sink took nothing *because it is over a limit it
keeps for its destination*: the seconds after which the same report may be
sent again. The ingest endpoint answers it as a retryable 503, not as a
lost report.

### *class* heed.SiteverifyBotVerifier(secret, \*, verify_url='https://challenges.cloudflare.com/turnstile/v0/siteverify', expected_hostnames=None, timeout=5.0, max_token_chars=4096, http_post=<function \_urllib_post_form>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Turnstile / hCaptcha verification (both speak the same siteverify protocol).

Fails closed: a missing token, a network error, or a malformed answer all verify
as False. `expected_hostnames`, when given, also rejects tokens solved on
another site. `http_post` is injectable (tests never touch the network).

### *class* heed.Status(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

Lifecycle of a report (flattened; see misc/docs/design.md for the full map).

### *class* heed.StoreSink(store)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Persist each report as JSON into a dol-style store keyed by report id.

The zero-configuration default when no external sink (e.g. GitHub) is configured.
`store` is any `MutableMapping[str, str]` (a plain dict, a `dol` file store,
S3, …) — dependency-injected so the sink stays testable.

#### find_duplicates(report)

Cheap title-equality duplicate scan over stored reports.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

### *class* heed.Triage(\*, category, labels=<factory>, severity=Severity.medium, summary='', fallback=False)

Bases: `BaseModel`

A triage proposal for one report (a suggestion, never applied silently).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.Verdict(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

A moderator’s decision about one report.

### heed.accept_all(report)

The default moderator: everything goes straight to the sink.

* **Return type:**
  [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)

### heed.add_comment(store, thread, submission, `*`, moderator=False)

Store `submission` in `thread`’s `store`; return the stored comment.

* **Return type:**
  [`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)

### heed.attachment_headers(media_type, `*`, filename=None, cross_origin=False)

Headers for serving a stored screenshot (issue #15). Use them on every response
that returns attachment bytes, ideally from an origin separate from the app’s.

Only the image types heed accepts are served as themselves; anything else is sent as
an opaque download. Embedding is limited to the same site
(`Cross-Origin-Resource-Policy: same-site`) unless `cross_origin=True`, which a
screenshot embedded elsewhere (e.g. in a GitHub issue) needs.

```pycon
>>> h = attachment_headers("image/png", filename="r1.png")
>>> h["Content-Type"], h["X-Content-Type-Options"], h["Content-Disposition"]
('image/png', 'nosniff', 'inline; filename="r1.png"')
>>> attachment_headers("text/html")["Content-Type"]
'application/octet-stream'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### heed.chain_moderators(\*moderators)

Combine moderators; the most severe verdict wins (reject > hold > accept).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)]

### heed.changelog(items)

Shipped items, newest first (undated ones last).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### heed.delete_comment(store, comment_id)

Delete one comment; `False` if there was none (or the id is invalid).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.discard_held(report_id, `*`, holding_store, attachment_store=None)

Delete a held report for good, with its attachments (e.g. a screenshot).

The report leaves holding first, so a release that took it meanwhile wins and this
raises `KeyError` before touching its attachments; a crash between the two steps
leaves an orphaned screenshot, never a report pointing at a deleted one. Raises
`KeyError` when `report_id` is not held. A report whose text no longer parses is
still deleted, but its attachments cannot be named and are left. Run it serialised
with [`release_held()`](_autosummary/heed.html.md#heed.release_held) for the same report.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.email_moderator(emails)

A moderator check passing requests whose authenticated email is in `emails`.

It reads `request.state.user_email`, which an auth middleware sets (enlace_auth
does, on public apps too, when the visitor has a session).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`Request`], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### heed.feedback_instructions(consent='elicit')

Lines for the connector’s `instructions`: when to offer the tool, and how.

The wording follows the consent mode, so the assistant never tells the person
something the server does not do.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.find_duplicates(report, candidates, `*`, k=5, min_score=0.25, confirm=None, confirm_threshold=0.5)

Likely duplicates of `report` among `candidates`, best first.

Reports already marked duplicate, and `report` itself, are skipped. With
`confirm`, each retrieved candidate is re-scored by it and kept only at
`confirm_threshold` or more; a judge that raises drops that candidate.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

### heed.forget(store, caller)

Delete every report filed under `caller` (an erasure request); the count.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.github_sink_from_token(repo, token, \*\*kwargs)

Build a GitHubIssuesSink that creates issues in `repo` (‘owner/name’).

Requires the `github` extra. `token` is a server-side credential (a GitHub
App installation token or a PAT) — never shipped to the browser.

* **Return type:**
  [`GitHubIssuesSink`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.GitHubIssuesSink)

### *async* heed.give_feedback(kind='correction', summary='', what_happened='', expected='', user_words='', about_tool='', about_call='', rating=0, capture='explicit', confirm='', ctx=None)

Passes the person’s feedback on this connector to the people who maintain it.

Feedback is a correction (an answer was wrong), a problem, praise, an idea or
a question. Nothing is sent without the person’s yes: either the person’s app asks them, or the call returns the exact text and a `confirm` token to show them, and a second call with that token sends it.

* **Parameters:**
  * **kind** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – “correction” (an answer was wrong), “problem” (something failed),
    “praise” (it was right or helpful), “idea”, or “question”.
  * **summary** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – one short line saying what this is about.
  * **what_happened** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – what was asked and what came back, in plain words.
  * **expected** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – what the person expected instead (for a correction).
  * **user_words** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the person’s own words, quoted, only if they agree to share
    them.
  * **about_tool** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the tool of this connector the feedback is about, if any.
  * **about_call** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the id the connector’s answer carried (its `request_id`),
    when the feedback is about one answer.
  * **rating** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – 1 (bad) to 5 (good), or 0 for none.
  * **capture** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – “explicit” if the person asked to give feedback, “implicit” if
    it was offered after they corrected or praised an answer.
  * **confirm** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the token from a preview, after the person said yes.
* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### heed.hold_all(report)

Full pre-moderation: every report waits for a human.

* **Return type:**
  [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)

### heed.list_comments(store)

A thread’s comments, oldest first. Unreadable entries are skipped.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)]

### heed.make_app(sink, `*`, config=None, attachment_store=None, prefix='/heed', serve_widget=True, \*\*router_kwargs)

A standalone FastAPI app serving the heed router under `prefix`.

With `serve_widget` (the default) it also serves the built widget at
`{prefix}/widget/{file}` (see [`heed.widget`](_autosummary/heed.widget.html.md#module-heed.widget)), so one host both hands out the
script and receives its reports.

* **Return type:**
  `FastAPI`

### heed.make_attachment_app(attachment_store, \*\*router_kwargs)

A standalone app serving only the attachment route (no docs, no OpenAPI): run it
on the dedicated attachment origin. Keyword arguments go to
`make_attachment_router`.

* **Return type:**
  `FastAPI`

### heed.make_attachment_router(attachment_store, `*`, config=None, signer=None, allow_unsigned=False, allowed_hosts=None, cross_origin=False, cache_control=None, max_bytes=None, path='/attachments', ref_pattern=re.compile('[0-9a-f]{32}\\\\.(?:png|jpg|webp)'))

A router serving `GET {path}/{ref}` from `attachment_store`, read-only.

Every response that returns bytes carries `attachment_headers`; the bytes are
re-sniffed, and anything that is not the image its extension names is sent as an
opaque download. A missing, malformed, unsigned or expired ref is the same bare 404,
so the route is no oracle for which reports exist; a wrong `Host` is a 421 (a
deployment error worth seeing). Behind a reverse proxy, the `Host` checked is the
one the proxy forwards: keep it the browser’s (Caddy and nginx can).

* **Parameters:**
  * **attachment_store** ([`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]) – Where `process_submission` put the screenshots.
  * **config** ([`HeedConfig`](_autosummary/heed.config.html.md#heed.config.HeedConfig) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Defaults for `signer` (`attachment_signing_key`,
    `attachment_url_ttl_seconds`) and `allowed_hosts`
    (`attachment_hosts`).
  * **signer** ([`AttachmentSigner`](_autosummary/heed.serving.html.md#heed.serving.AttachmentSigner) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Required unless `allow_unsigned`: report ids are not secret.
  * **allow_unsigned** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Serve any ref without a signature (a ref is then the
    capability). Only for stores whose every screenshot may be public.
  * **allowed_hosts** ([`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Hostnames this route answers on: the dedicated attachment origin.
    Required (here or as `config.attachment_hosts`): `ANY_HOST` says any
    host is fine, which is only right when the route has no origin of its own.
  * **cross_origin** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – `Cross-Origin-Resource-Policy: cross-origin`, which an image
    embedded in a GitHub issue needs (GitHub’s camo proxy fetches it).
  * **cache_control** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Replaces the `Cache-Control` of a served image (default
    `private, no-store`), e.g. `public, max-age=300` if GitHub’s camo proxy
    should cache signed, cross-origin images. Defaults to
    `config.attachment_cache_control`.
  * **max_bytes** ([`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Stored values larger than this are not served (a bare 404 and a
    warning). Defaults to `config.max_screenshot_bytes`. It does not stop a
    store from reading the value into memory; it keeps serving from relying on
    the ingest cap alone.
  * **ref_pattern** ([`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern)) – Refs to serve (full match); the default is what heed writes.
* **Return type:**
  `APIRouter`

### heed.make_attachment_store(rootdir=None, \*, delete_func=<built-in function remove>, follow_symlinks=False)

A bytes store for attachments. In-memory unless `rootdir` is given.

Deletion is permanent by default, for the reason given in `make_report_store`.
Reading a key whose file is a symlink leading outside `rootdir` raises
`KeyError`, so a misconfigured root cannot make the attachment route serve other
files; `follow_symlinks=True` opts out.

```pycon
>>> make_attachment_store()
{}
```

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.make_bot_verifier(provider, secret, \*\*kwargs)

Return a verifier, or `None` (gate off) when no secret is configured.

`provider` defaults to `"turnstile"` when a secret is given.

* **Return type:**
  [`BotVerifier`](_autosummary/heed.security.html.md#heed.security.BotVerifier) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.make_heuristic_moderator(`*`, max_links=3, blocked_terms=(), on_blocked_term=Verdict.hold)

Hold reports with more than `max_links` links or any of `blocked_terms`.

Cheap, dependency-free spam signals. Holding (not rejecting) is the default so a
false positive costs a human click, not a lost report.

```pycon
>>> mod = make_heuristic_moderator(max_links=1, blocked_terms=["casino"])
>>> from heed.base import Identity
>>> def r(body): return Report(title="t", body=body, identity=Identity(anon_id="a"))
>>> [mod(r(b)).value for b in ["ok", "http://a http://b", "best CASINO"]]
['accept', 'hold', 'hold']
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)]

### heed.make_holding_store(rootdir=None, \*, delete_func=<built-in function remove>)

A report store for held reports, with a dedicated claims store beside it.

`release_held` and `recover_claimed` find the claims store on the holding store
(`heed_claims`), so a release lists only the reports being released right now,
not every held report (issue #21), and nothing listing holding (a moderation view,
`StoreSink.find_duplicates`) ever sees a claim. With `rootdir`, claims live in a
sibling directory, `<rootdir>.claims` (a subdirectory would show up in the
holding store’s recursive listing). It also carries the atomic move a release claims
with (`heed_claim_move`: `os.rename` on disk, `dict.pop` in memory), so two
releases of one report at the same moment cannot both send it (issue #24).

```pycon
>>> held = make_holding_store()
>>> held["r1"] = "{}"
>>> list(held), dict(held.heed_claims)
(['r1'], {})
```

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.make_image_sanitizer(name='auto', `*`, max_pixels=8500000, max_concurrent=2, busy_wait_seconds=2.0)

Build a sanitizer from the `image_sanitizers` registry by name.

Fails at construction (not on the first upload) when the name is unknown or its
dependency is missing.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### heed.make_rate_limiter(backend='memory', `*`, max_per_window, window_seconds=60.0, namespace='ip', redis_url=None, max_keys=100000, redis_socket_timeout=0.5)

Build a limiter from the `rate_limiter_backends` registry by name.

* **Return type:**
  [`RateLimiter`](_autosummary/heed.security.html.md#heed.security.RateLimiter)

### heed.make_report_store(rootdir=None, \*, delete_func=<built-in function remove>)

A text store for report JSON. In-memory unless `rootdir` is given.

Deleting a key removes the file for good (`os.remove`). dol’s own default moves it
to the OS trash, which would keep a copy of every deleted, claimed or released
report – and reports can carry personal data. Pass `delete_func` to opt back in.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.make_review_app(rootdir=None, \*, is_moderator=<function no_moderator>, trusted_proxies=(), rate_limiter=None, rate_limit_per_minute=10, max_comments_per_thread=500, serve_shell=True, gate=None)

The review API (and, with `serve_shell`, the page at `/`).

Routes: `GET /pages/{id}`, `GET /pages/{id}/media/{name}` (byte ranges;
`?download=1` serves it as an attachment, so a phone saves the file),
`GET|POST /threads/{id}`, `DELETE /threads/{id}/{comment}` (moderators),
`GET /ui/review.{js,css}`. There is deliberately no HTTP listing of pages:
it would hand every capability to any script running as the owner (the CLI’s
`ls` lists them).

A page given a password, an expiry or a revoke ([`publish_review()`](_autosummary/heed.html.md#heed.publish_review),
`heed-feedback review revoke`) is gated by `gate` (a `ReviewGate`, built
over `rootdir` with `trusted_proxies` by default): 401 until `POST
/pages/{id}/unlock` `{"password": ...}` sets a cookie, 410 once expired, 404
once revoked. Pages with no such record are open, as ever.

* **Return type:**
  `FastAPI`

### heed.make_router(sink, \*, config=None, attachment_store=None, rate_limiter=None, origin_rate_limiter=None, origin_share_limiter=None, origin_hard_limiter=None, bot_verifier=None, user_dependency=None, resolve_sink=None, moderator=None, holding_sink=None, image_sanitizer=None, redactor=<function redact_text>)

Build a FastAPI APIRouter exposing `POST /report` (and its CORS preflight).

Run standalone via [`make_app()`](_autosummary/heed.html.md#heed.make_app), or `include_router` it into an enlace app.
Provide `user_dependency` (a FastAPI dependency returning a user id or None) to
bind identity when an auth layer like enlace_auth is present.

Hardening defaults come from `config`; any piece can be injected instead:
`rate_limiter` (per client IP), `origin_rate_limiter` (per Origin),
`origin_share_limiter` (per Origin and IP bucket: what an over-limit origin still
admits from each bucket, see `config.origin_fair_share_per_minute`),
`origin_hard_limiter` (admitted reports per Origin, whatever the shares) and
`bot_verifier` (by default built from `config.bot_secret`, i.e. off until a
secret is configured) and `image_sanitizer` (by default from
`config.screenshot_sanitizer`: re-encode with Pillow, else a pure-Python strip).
Opt-in console/network capture (`config.accept_console`/`accept_network`) is
masked by `redactor` before any sink sees it; a field the config does not accept
is never parsed.

Routing is decided server-side, never by the browser: `resolve_sink` maps the
validated origin to that site’s sink (`sink` is then the fallback and may be
None; an origin resolving to no sink gets 403). `moderator` may hold reports in
`holding_sink` (required with a moderator) or reject them; see `routing.py`.

* **Return type:**
  `APIRouter`

### heed.make_thread_router(threads=None, \*, thread_exists=<function valid_id>, is_moderator=<function no_moderator>, rate_limiter=None, rate_limit_per_minute=10, thread_rate_limiter=None, thread_rate_limit_per_hour=120, max_comments_per_thread=500, trusted_proxies=(), honeypot_field='website', on_comment=None, thread_gate=None)

The HTTP surface of comment threads (`threads`: thread id -> its store).

`GET /threads/{thread}` lists, `POST /threads/{thread}` adds (a JSON body:
`author`, `body`, optional `at_ms` and `media`),
`DELETE /threads/{thread}/{id}` deletes when `is_moderator(request)` and the
request carries the `X-Heed-Moderate` header. A thread for which
`thread_exists` is false answers 404 to everything, which is how a host makes
threads capabilities; `thread_gate(request, thread)` is called on every request
to an existing thread and raises `HTTPException` to refuse it (a password, say).
A filled `honeypot_field` is accepted silently and
stored nowhere. Behind a reverse proxy, set `trusted_proxies` or every visitor
shares the proxy’s rate-limit bucket.

```pycon
>>> from fastapi import FastAPI
>>> from fastapi.testclient import TestClient
>>> app = FastAPI(); app.include_router(make_thread_router())
>>> client = TestClient(app)
>>> client.post("/threads/t1", json={"author": "Thor", "body": "hi"}).status_code
201
>>> [c["body"] for c in client.get("/threads/t1").json()["comments"]]
['hi']
```

* **Return type:**
  `APIRouter`

### heed.make_widget_router(`*`, asset_dir=None)

A router serving the built widget at `GET /widget/{name}`.

Include it beside [`heed.make_router()`](_autosummary/heed.html.md#heed.make_router) (`make_app` does) so the widget is
served from the same host that receives its reports. `asset_dir` defaults to the
files shipped in the package; point it elsewhere to serve another build.

* **Return type:**
  `APIRouter`

### heed.mark_duplicate(store, report_id, `*`, of)

Record that stored report `report_id` duplicates `of` (both must exist).

* **Return type:**
  [`Report`](_autosummary/heed.base.html.md#heed.base.Report)

### heed.mk_feedback_tool(sink=None, \*, server, version='', consent='elicit', recent_calls=None, caller=<function \_token_caller>, redactor=None, operator='the team that maintains this connector', name='give_feedback', ttl_s=1800, pending=None, clock=<built-in function time>, submit=None, pipeline_options=None, rate_limit=(30, 3600.0), elicit_timeout_s=120.0, include_caller=None, retention_days=365, destination=None, facts=None, about_call_pattern=None)

A `give_feedback` tool for an MCP server, as an async function.

* **Parameters:**
  * **sink** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]) – where reports go (any heed sink: `StoreSink`, `GitHubIssuesSink`,
    `CategorySink`). Default: report files under
    `default_feedback_dir()` (or `$HEED_FEEDBACK_DIR`), created on the
    first send.
  * **server** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s name, stamped on every report.
  * **version** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s version, stamped on every report.
  * **consent** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `"elicit"` (default), `"preview"` or `"none"` (see the module).
  * **recent_calls** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`RecentCalls`](_autosummary/heed.connector.html.md#heed.connector.RecentCalls)]) – a [`RecentCalls`](_autosummary/heed.html.md#heed.RecentCalls) the server’s usage logger feeds; its last
    calls for the session or caller are attached (names and outcomes only).
  * **caller** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – who is calling; default the verified OAuth token’s e-mail or subject.
  * **redactor** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – masks text before the preview. Default: secrets and personal data
    go, record ids and version numbers stay (see the module); with `consent`
    `"none"`, [`heed.redact.redact_text()`](_autosummary/heed.redact.html.md#heed.redact.redact_text), which masks more.
  * **operator** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – how the preview names who receives the feedback.
  * **name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the tool’s name.
  * **ttl_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – how long a preview waits for its yes.
  * **pending** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – where previews wait for their yes (token -> JSON). Default: this
    process’s memory. With several workers or replicas, pass a store they
    share (a `dol` store on a shared folder, redis), or a confirm that
    lands on another worker finds nothing. It holds the draft text (and
    the caller’s name when `include_caller`) for up to `ttl_s`: keep
    it private (a folder only the server can read).
  * **clock** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`float`](https://docs.python.org/3/builtins/functions.html#float)]) – time source (tests).
  * **submit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – the pipeline (default [`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **pipeline_options** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – more keywords for the pipeline: `moderator`,
    `holding_sink`, `config` (see [`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **rate_limit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`float`](https://docs.python.org/3/builtins/functions.html#float)]]) – `(items, seconds)` one caller may send (per process), or
    `None`.
  * **elicit_timeout_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – how long to wait for the person’s answer to the client’s
    dialog before falling back to a preview.
  * **include_caller** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – store the caller’s sign-in name with each report (the
    preview says so). Default: only in a [`StoreSink`](_autosummary/heed.sinks.store.html.md#heed.sinks.store.StoreSink)
    (a private store); a sink you pass that may be read more widely (an
    issue tracker) gets no name unless you say `True`. Turn it off where
    named feedback is not wanted, e.g. a client’s staff, unless they were told.
  * **retention_days** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – delete reports older than this from the default store at each
    send (`None` keeps them; a sink you pass keeps its own policy).
  * **destination** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – how the preview says where the report ends up. Default from
    the sink: “kept in a private store”, or, for `GitHubIssuesSink`,
    “posted as a GitHub issue, readable by anyone if the repository is
    public”.
  * **facts** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]) – what the server knows about the answer the feedback is about: called
    with the `about_call` id the assistant passed (`""` when none) and
    returning short `{name: value}` facts (the data snapshot, the version of
    the part that answered), stored with the report and listed in the preview.
    The server’s own record, so only the id comes from the assistant.
  * **about_call_pattern** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – a regular expression the whole `about_call` must match
    (the shape of your ids); anything else is dropped before the preview, so
    the field cannot carry other text. Default: any short text is kept.

Use [`feedback_instructions()`](_autosummary/heed.html.md#heed.feedback_instructions) with the same `consent` for the server’s
instructions.

### heed.new_report_id()

Return a fresh opaque report id (uuid4 hex).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.pop_claim_move(holding_store, report_id, claims, claim_key)

The atomic claim move for in-process stores: `dict.pop` is atomic, so of two
threads releasing one report only one gets it.

```pycon
>>> held, claims = {"r1": "{}"}, {}
>>> pop_claim_move(held, "r1", claims, "r1--token")
>>> held, claims
({}, {'r1--token': '{}'})
>>> pop_claim_move(held, "r1", claims, "r1--other")
Traceback (most recent call last):
  ...
KeyError: 'r1'
```

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.process_submission(submission, sink, \*, origin='', user=None, screenshot=None, screenshot_media_type='image/png', attachment_store=None, config=None, id_gen=<function new_report_id>, clock=<function utcnow>, moderator=<function accept_all>, holding_sink=None, redactor=<function redact_text>)

Enrich `submission` into a Report, store any screenshot, and route to `sink`.

Returns the (report, sink-result) pair. The server owns id/created_at/identity/
origin/status — never the client. Opt-in capture (console/network) is dropped
unless enabled in `config`, and what is kept is passed through `redactor`
(personal data and secrets masked, see `redact.py`) whatever the widget did.
`moderator` decides first: `hold` sends the report
(status `held`) to `holding_sink` instead, `reject` drops it (status
`declined`).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Report`](_autosummary/heed.base.html.md#heed.base.Report), [`SinkResult`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.SinkResult)]

### heed.prune(store, `*`, older_than_days, now=None)

Delete reports created more than `older_than_days` ago; the count.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.publish_review(media, `*`, title=None, note=None, rootdir=None, to=None, password=None, expires=None)

Publish `media` as a new review page (or add it to page `to`).

`password` and `expires` (`"7d"`, `"2026-11-01"`, `"never"`) gate the
page ([`heed.review_access`](_autosummary/heed.review_access.html.md#module-heed.review_access), needs the `gate` extra); on an existing page they
change only what is given. Neither: the page is open to whoever has the link.

The files are copied into the data root. Adding to an existing page keeps its
link and its thread, so a new cut can go where the old one’s comments are; a file
with the name of one already on the page replaces it.

* **Return type:**
  [`ReviewPage`](_autosummary/heed.review.html.md#heed.review.ReviewPage)

### heed.recover_claimed(\*, holding_store, claimed_store=None, stale_after=None, clock=<built-in function time>)

Return every claimed report to holding, and the ids returned.

A claim outlives its [`release_held()`](_autosummary/heed.html.md#heed.release_held) only if the process died mid-release
(the sink may or may not have accepted the report, so a recovered report may be
sent twice – never zero times). Pass the same `claimed_store` as to
[`release_held()`](_autosummary/heed.html.md#heed.release_held).

An in-flight release’s claim looks the same as a stranded one. With one process,
call this when no release is running (e.g. at startup) and leave `stale_after`
unset: every claim is recovered. With several workers, one worker’s startup can
overlap another’s release, so pass `stale_after` (seconds; longer than any sink
call can take plus the clock skew between workers, e.g. `600`): only claims older
than that are recovered (and claims stamped further ahead than that, by a clock
running fast). Claims made before claim keys carried a time count as stale. A
release whose claim is recovered anyway puts the report back in holding and fails.
Beside a dedicated claims store, `claimed--` claims an older heed left in holding
are recovered too (which lists holding once).

Only a valid report (whose own id matches its claim key) is ever written to
holding, and a valid holding copy is never replaced: a claim whose report is
intact in holding is just dropped (even a torn one), and one whose holding copy
is torn or missing restores it. Otherwise a claim that is not a valid report is
left in place, and not returned.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### heed.redact_text(text)

Replace personal data and secrets in `text` by placeholders.

```pycon
>>> redact_text("Authorization: Bearer abc.def.ghi")
'Authorization: [redacted]'
>>> redact_text("paid with 4111 1111 1111 1111, order 1234567890123")
'paid with [card], order 1234567890123'
>>> redact_text('{"password": "hunter2", "user": "ana"}')
'{"password": "[redacted]", "user": "ana"}'
```

URLs in the text are masked like request URLs ([`redact_url()`](_autosummary/heed.html.md#heed.redact_url)) first:

```pycon
>>> redact_text("callback https://app.example/cb?code=4/0AbC&state=x failed")
'callback https://app.example/cb?code=[redacted]&state=[redacted] failed'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.redact_url(url, \*, redactor=<function redact_text>)

`url` without credentials, fragment or query values (keys are kept).

Path segments that look like ids (all digits, or 12+ characters with a digit) or
handles (`@name`) are replaced, path parameters dropped, and the rest of each
segment redacted as text.

```pycon
>>> redact_url("/api/users/ana@example.com?q=1")
'/api/users/[email]?q=[redacted]'
>>> redact_url("https://app.example/reset/9f8e7d6c5b4a3f2e;jsessionid=X/42")
'https://app.example/reset/[id]/[id]'
>>> redact_url("https://app.example/r/AbCdEfGhIjKlMnOpQr%2Fx/eyJhbGci.eyJzdWIi.sigpart")
'https://app.example/r/[id]/[id]'
>>> redact_url("mailto:ana@example.com")
'mailto:[redacted]'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.reencode_image(data, media_type, `*`, max_pixels=8500000)

Strip `data`, then decode it and save its first frame afresh, same format.

Images over `max_pixels` are refused before any pixel is decoded (a small file can
declare a huge canvas). Nothing but pixels (and PNG palette transparency) is carried
over: no comment, EXIF, ICC profile or other metadata. Raises `ValueError` on a
malformed, oversized or too costly image.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### heed.release_held(report_id, \*, holding_store, sink=None, resolve_sink=None, claimed_store=None, claim_move=None, clock=<built-in function time>)

Release a held report: route it on and remove it from holding.

`holding_store` is the store behind the holding sink (a `StoreSink`’s
`.store`). The destination is `sink`, or — for a multi-site backend — the sink
`resolve_sink` gives for the report’s own origin (pass exactly one).

The report is claimed before submitting, so a second release while the first is in
flight finds nothing to send. Claiming *moves* it: it is written under a claim key
of its own (`<id>--<time>-<token>`) in the claims store and only then deleted
from holding. The claims store is `claimed_store` if given, else the one a
`make_holding_store` store carries, else (legacy) `holding_store` itself under a
`claimed--` prefix – which makes every release list the whole holding store.
If the sink fails the report is put back in holding (by the same atomic move it was
claimed with, when there is one, so no release ever reads a half-written report);
a release only ever deletes its own claim, and only once the sink has accepted the
report or it is back in holding. So a crash at any point leaves the report in
holding, in the claims, or in both – never lost – and [`recover_claimed()`](_autosummary/heed.html.md#heed.recover_claimed)
returns stranded claims to holding. A report with a claim is not released again
until then.

Two releases of the same report at the same moment send it once when the claim is
an atomic move (`claim_move`, a [`heed.storage.ClaimMove`](_autosummary/heed.storage.html.md#heed.storage.ClaimMove)): only one of them
gets the report, the other raises `KeyError`. A `make_holding_store` store
carries one (`os.rename` on disk, `dict.pop` in memory) and it is used when
`claim_move` is not given and the claims store is that store’s own (not through
a `dol` wrapper of it, whose keys differ). Otherwise
claiming is a copy and a delete on a plain mapping, and one interleaving leaves a
claim on a report the other release already sent, so the next
[`recover_claimed()`](_autosummary/heed.html.md#heed.recover_claimed) sends it again (issue #24): serialise releases of one
report, or pass `claim_move` (e.g. a Redis `RENAMENX`).

* **Return type:**
  [`SinkResult`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.SinkResult)

### heed.rename_claim_move(holding_store, report_id, claims, claim_key)

The atomic claim move for file stores (`dol` `Files`/`TextFiles`) on one
filesystem: `os.rename`, so of two processes releasing one report only one gets
it. Raises `FileNotFoundError` if the claims directory is missing, and refuses
(`ValueError`) a store whose keys do not resolve to absolute paths under its
`rootdir` (e.g. one wrapped by a key codec) or a held report that is a symlink.
On Windows a rename of a file open elsewhere raises `PermissionError`; the report
stays held.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.reports_of(store, caller)

Every report filed under `caller` (an access request), as JSON-ready dicts.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### heed.review_url(page_id, base_url=None)

The shareable link of a page: the base URL with the id as its fragment.

```pycon
>>> review_url("abc", "https://apps.example/review")
'https://apps.example/review/#abc'
>>> review_url("abc", "")  # no base URL: the fragment alone
'#abc'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.roadmap(items)

Items still to come, started first; most-voted first within each stage.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### heed.score_lines(reports, `*`, salt=None, assistant_only=True)

Score lines for `reports`, oldest first.

`assistant_only` keeps the reports filed from a conversation
([`heed.connector`](_autosummary/heed.connector.html.md#module-heed.connector)); turn it off to score widget reports too (their `value`
is `None`: a widget report carries no polarity). `salt`: see
`resolve_salt()`.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### heed.screenshot_url_resolver(base_url, signer, `*`, ref_pattern=re.compile('[0-9a-f]{32}\\\\.(?:png|jpg|webp)'))

A `GitHubIssuesSink(screenshot_url=...)` callable: the report’s first image
attachment as a (signed) URL under `base_url`, or None.

Pass `signer=None` only if the attachment route was built with `allow_unsigned`.
Refs the route would not serve (`ref_pattern`) get no URL.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### heed.sinks_by_origin(sinks, `*`, default=None)

A resolver from an `{origin: sink}` mapping (origins compared normalized).

Unknown origins resolve to `default`; with no default they resolve to None, and
the router refuses them.

```pycon
>>> from heed.sinks import StoreSink
>>> a = StoreSink({})
>>> resolve = sinks_by_origin({"https://a.example": a})
>>> resolve("HTTPS://A.example/") is a, resolve("https://b.example")
(True, None)
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]]

### heed.strip_image(data, media_type)

Keep only what renders the image; truncate at its end. Pure Python.

Raises `ValueError` when `data` is not a well-formed `media_type` image, or
one too costly to decode (over `MAX_JPEG_SCANS` scans, `_MAX_PARTS` parts).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### heed.token_moderator(token, `*`, also=None)

A moderator check that needs a secret the owner types in, not a login.

On an origin shared with other apps, a session cookie is ambient authority: any
script running there while the owner is logged in can call the API *as* the owner.
A secret in a request header is not ambient (the review page keeps it in memory,
never in storage), so such a script can neither delete comments nor post badged as
the owner. `also` (e.g. [`email_moderator()`](_autosummary/heed.html.md#heed.email_moderator)) is required too, when given.

Use a random token (`secrets.token_urlsafe(24)`). This raises the bar, it is not a
wall: a hostile script on the same origin can still open the review page in a frame
and hook it before the owner types the token, or phish with its own prompt. A
dedicated origin for the review app is the real fix.

```pycon
>>> from types import SimpleNamespace as NS
>>> check = token_moderator("s3cret-token-value")
>>> check(NS(headers={"X-Heed-Moderator-Token": "s3cret-token-value"}))
True
>>> check(NS(headers={}))
False
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`Request`], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### heed.triage(report, `*`, llm=None, labels=('ui', 'performance', 'crash', 'data-loss', 'security', 'accessibility', 'docs', 'auth', 'mobile'))

Propose a triage for `report`: by `llm` when given, else by keywords.

A model that raises or answers badly never fails the call: the safe default
(`fallback=True`) comes back instead.

* **Return type:**
  [`Triage`](_autosummary/heed.html.md#heed.Triage)

### heed.widget_contract(config=None)

What the widget sends and the limits it must respect (from heed’s SSOT).

`config` supplies the server-configurable names (honeypot, bot token field) and
the screenshot cap; their defaults are what the widget assumes unless an embedder
overrides them.

```pycon
>>> widget_contract()["categories"]
['bug', 'feature', 'question', 'other']
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### Modules

| [`base`](_autosummary/heed.base.html.md#module-heed.base)                   | Domain model for heed — the single source of truth shared by widget and backend.                                                          |
|------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| [`board`](_autosummary/heed.board.html.md#module-heed.board)                 | The read side of a feedback inbox: what a public board may show.                                                                          |
| [`config`](_autosummary/heed.config.html.md#module-heed.config)               | Configuration for the heed backend (smart defaults; keyword-only).                                                                        |
| [`connector`](_autosummary/heed.connector.html.md#module-heed.connector)         | Feedback from inside an assistant conversation: one tool any MCP connector adds.                                                          |
| [`dedup`](_autosummary/heed.dedup.html.md#module-heed.dedup)                 | Duplicate detection in two stages: cheap retrieval, then confirmation (#8).                                                               |
| [`images`](_autosummary/heed.images.html.md#module-heed.images)               | Neutralise uploaded screenshots before they are stored (issue #15).                                                                       |
| [`ingest`](_autosummary/heed.ingest.html.md#module-heed.ingest)               | The ingest layer — build a Report from a submission and route it to a sink.                                                               |
| [`mcp`](_autosummary/heed.mcp.html.md#module-heed.mcp)                     | The feedback queue as an MCP server (the `mcp` extra) (#8).                                                                               |
| [`pipeline`](_autosummary/heed.pipeline.html.md#module-heed.pipeline)           | The submission pipeline: a [`ReportSubmission`](_autosummary/heed.base.html.md#heed.base.ReportSubmission) becomes a Report. |
| [`queue`](_autosummary/heed.queue.html.md#module-heed.queue)                 | The feedback queue as plain functions: list, get, triage, dedup, create, close (#8).                                                      |
| [`redact`](_autosummary/heed.redact.html.md#module-heed.redact)               | Redaction of personal data and secrets in captured console and network entries.                                                           |
| [`review`](_autosummary/heed.review.html.md#module-heed.review)               | Review pages: media (a video, audio, images) with a comment thread under it.                                                              |
| [`review_access`](_autosummary/heed.review_access.html.md#module-heed.review_access) | Access control for review pages: an optional password, expiry and revoke.                                                                 |
| [`routing`](_autosummary/heed.routing.html.md#module-heed.routing)             | Where a report goes: server-side site resolution and moderation (holding state).                                                          |
| [`scores`](_autosummary/heed.scores.html.md#module-heed.scores)               | Feedback as score lines, for a monitoring loop to count.                                                                                  |
| [`security`](_autosummary/heed.security.html.md#module-heed.security)           | Public-endpoint hardening (the ingest endpoint is unauthenticated and hostile).                                                           |
| [`serving`](_autosummary/heed.serving.html.md#module-heed.serving)             | Serve stored screenshots: a read-only route meant for its own origin (issue #19).                                                         |
| [`sinks`](_autosummary/heed.sinks.html.md#module-heed.sinks)                 | Sinks: pluggable report destinations (strategy pattern).                                                                                  |
| [`storage`](_autosummary/heed.storage.html.md#module-heed.storage)             | Storage helpers — dol-backed stores for reports and binary attachments.                                                                   |
| [`threads`](_autosummary/heed.threads.html.md#module-heed.threads)             | Comment threads: a persistent, public, append-mostly conversation per key.                                                                |
| [`widget`](_autosummary/heed.widget.html.md#module-heed.widget)               | Serve the embeddable widget, and state the contract it is built against.                                                                  |


# _autosummary/heed.base.html.md

# heed.base

Domain model for heed — the single source of truth shared by widget and backend.

Everything that crosses the widget↔backend boundary, or moves between the ingest
layer and a sink, is one of the Pydantic models defined here. The widget POSTs a
[`ReportSubmission`](_autosummary/heed.base.html.md#heed.base.ReportSubmission) (what an untrusted client may assert); the backend enriches
it into a [`Report`](_autosummary/heed.base.html.md#heed.base.Report) (server-assigned id, timestamp, resolved identity, validated
origin, status) before handing it to a sink.

### Functions

| [`new_report_id`](_autosummary/heed.base.html.md#heed.base.new_report_id)()           | Return a fresh opaque report id (uuid4 hex).                            |
|----------------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`normalize_newlines`](_autosummary/heed.base.html.md#heed.base.normalize_newlines)(text)  | Turn CRLF and lone CR into LF, so a line break counts as one character. |
| [`strip_control_chars`](_autosummary/heed.base.html.md#heed.base.strip_control_chars)(text) | Remove control characters (keeping tab/newline/CR) from untrusted text. |
| [`utcnow`](_autosummary/heed.base.html.md#heed.base.utcnow)()                  | Return the current UTC time (an injectable clock seam for tests).       |

### Classes

| [`Attachment`](_autosummary/heed.base.html.md#heed.base.Attachment)(\*[, kind, media_type, size])          | A stored binary artifact (e.g. a screenshot), referenced by store key.       |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`Category`](_autosummary/heed.base.html.md#heed.base.Category)(\*values)                                | What kind of feedback a report is.                                           |
| [`Environment`](_autosummary/heed.base.html.md#heed.base.Environment)(\*[, user_agent, browser, os, ...])   | Client environment captured by default (no PII beyond the user agent).       |
| [`Identity`](_autosummary/heed.base.html.md#heed.base.Identity)(\*, anon_id[, user])                     | Who submitted the report — anonymous by default.                             |
| [`LogEntry`](_autosummary/heed.base.html.md#heed.base.LogEntry)(\*, level, message[, at, source])        | One captured console entry (opt-in capture only).                            |
| [`NetEntry`](_autosummary/heed.base.html.md#heed.base.NetEntry)(\*, method, url[, status, ...])          | One captured network entry (opt-in; metadata only, never bodies).            |
| [`Report`](_autosummary/heed.base.html.md#heed.base.Report)(\*[, id, created_at, category, body, ...]) | A server-enriched report — the unit a sink receives.                         |
| [`ReportSubmission`](_autosummary/heed.base.html.md#heed.base.ReportSubmission)(\*[, category, body, ...])       | The (untrusted) payload a widget POSTs; server fields are assigned later.    |
| [`Status`](_autosummary/heed.base.html.md#heed.base.Status)(\*values)                                  | Lifecycle of a report (flattened; see misc/docs/design.md for the full map). |

### *class* heed.base.Attachment(`*`, kind='screenshot', media_type='image/png', ref, size=None)

Bases: `BaseModel`

A stored binary artifact (e.g. a screenshot), referenced by store key.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.Category(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

What kind of feedback a report is.

### *class* heed.base.Environment(\*, user_agent=None, browser=None, os=None, viewport=None, locale=None, device_pixel_ratio=None, extra=<factory>)

Bases: `BaseModel`

Client environment captured by default (no PII beyond the user agent).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.Identity(`*`, anon_id, user=None)

Bases: `BaseModel`

Who submitted the report — anonymous by default.

`anon_id` is an opaque random id (the default). `user` is set only when an
authenticated session is present (e.g. via enlace_auth). The client IP is NEVER
stored here — it is used transiently for rate limiting only.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.LogEntry(`*`, level, message, at=None, source=None)

Bases: `BaseModel`

One captured console entry (opt-in capture only).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.NetEntry(`*`, method, url, status=None, duration_ms=None, ok=None)

Bases: `BaseModel`

One captured network entry (opt-in; metadata only, never bodies).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.Report(\*, id=<factory>, created_at=<factory>, category=Category.bug, title, body='', page_url='', env=<factory>, attachments=<factory>, console=None, network=None, identity, origin='', status=Status.received, labels=<factory>, extra=<factory>)

Bases: `BaseModel`

A server-enriched report — the unit a sink receives.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.ReportSubmission(\*, category=Category.bug, title, body='', page_url='', env=<factory>, console=None, network=None, anon_id=None)

Bases: `BaseModel`

The (untrusted) payload a widget POSTs; server fields are assigned later.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.base.Status(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

Lifecycle of a report (flattened; see misc/docs/design.md for the full map).

### heed.base.new_report_id()

Return a fresh opaque report id (uuid4 hex).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.base.normalize_newlines(text)

Turn CRLF and lone CR into LF, so a line break counts as one character.

Browsers send every line break of a form field as CRLF; without this, a body at
the length limit would be refused for its line breaks.

```pycon
>>> normalize_newlines("a\r\nb\rc")
'a\nb\nc'
```

### heed.base.strip_control_chars(text)

Remove control characters (keeping tab/newline/CR) from untrusted text.

```pycon
>>> strip_control_chars("a\x00b\tc\u202ed")
'ab\tcd'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.base.utcnow()

Return the current UTC time (an injectable clock seam for tests).

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)


# _autosummary/heed.board.html.md

# heed.board

The read side of a feedback inbox: what a public board may show.

heed’s write path ends at a [`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink). A *board* (votes, a roadmap,
a changelog) is the read path over what the sinks accumulated, and it is a public
surface over untrusted, user-written text. This module fixes its shape before any UI
exists, so that the surface can be built on GitHub labels today and on a native store
later without touching the widget or the ingest layer:

- [`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem) – the **only** thing a board may expose: title, category, status,
  link, vote count, date. Never the body, identity, origin, environment or attachments.
- [`BoardSource`](_autosummary/heed.board.html.md#heed.board.BoardSource) – the protocol a sink implements to be listable
  (`BoardSource.public_items()`). [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink) answers
  `[]`, so a sink that cannot list simply has an empty board.
- [`roadmap()`](_autosummary/heed.board.html.md#heed.board.roadmap) and [`changelog()`](_autosummary/heed.board.html.md#heed.board.changelog) – the two views the design names, as pure
  functions over items. Votes rank; status partitions.

Items reach a board only when an operator opts them in (for the GitHub sink, by a
`public` label), because an unmoderated visitor title on a public page is an abuse
vector (`misc/docs/embedding-security.md`).

```pycon
>>> from heed.base import Category, Status
>>> items = [
...     PublicItem(ref="1", title="Dark mode", category=Category.feature,
...                status=Status.planned, votes=5),
...     PublicItem(ref="2", title="Export CSV", category=Category.feature,
...                status=Status.completed, votes=9),
...     PublicItem(ref="3", title="Offline", category=Category.feature,
...                status=Status.triaged, votes=1),
... ]
>>> [i.title for i in roadmap(items)]
['Dark mode', 'Offline']
>>> [i.title for i in changelog(items)]
['Export CSV']
```

### Module Attributes

| [`ROADMAP_STATUSES`](_autosummary/heed.board.html.md#heed.board.ROADMAP_STATUSES)   | Statuses that mean "still to come" (shown on a roadmap), in display order.   |
|---------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`CHANGELOG_STATUSES`](_autosummary/heed.board.html.md#heed.board.CHANGELOG_STATUSES) | Statuses that mean "shipped" (shown in a changelog).                         |

### Functions

| [`changelog`](_autosummary/heed.board.html.md#heed.board.changelog)(items)   | Shipped items, newest first (undated ones last).                        |
|---------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`roadmap`](_autosummary/heed.board.html.md#heed.board.roadmap)(items)     | Items still to come, started first; most-voted first within each stage. |

### Classes

| [`BoardSource`](_autosummary/heed.board.html.md#heed.board.BoardSource)(\*args, \*\*kwargs)             | Anything that can list its public items (an optional sink capability).   |
|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)(\*, ref, title[, category, ...]) | One board entry: the public projection of a stored report.               |

### *class* heed.board.BoardSource(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Anything that can list its public items (an optional sink capability).

### heed.board.CHANGELOG_STATUSES *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Status](_autosummary/heed.base.html.md#heed.base.Status), ...]* *= (Status.completed,)*

Statuses that mean “shipped” (shown in a changelog).

### *class* heed.board.PublicItem(`*`, ref, title, category=Category.feature, status=Status.received, url=None, votes=0, created_at=None, closed_at=None)

Bases: `BaseModel`

One board entry: the public projection of a stored report.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### heed.board.ROADMAP_STATUSES *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Status](_autosummary/heed.base.html.md#heed.base.Status), ...]* *= (Status.started, Status.planned, Status.triaged, Status.received)*

Statuses that mean “still to come” (shown on a roadmap), in display order.

### heed.board.changelog(items)

Shipped items, newest first (undated ones last).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### heed.board.roadmap(items)

Items still to come, started first; most-voted first within each stage.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]


# _autosummary/heed.config.html.md

# heed.config

Configuration for the heed backend (smart defaults; keyword-only).

Every knob has a safe default, so `HeedConfig()` works out of the box for a
single-worker deployment. [`HeedConfig.from_env()`](_autosummary/heed.config.html.md#heed.config.HeedConfig.from_env) reads the same knobs from
`HEED_*` environment variables, which is where secrets (the bot-gate key) and
infrastructure (the Redis URL) belong.

### Classes

| [`HeedConfig`](_autosummary/heed.config.html.md#heed.config.HeedConfig)(\*[, allowed_origins, ...])   | Knobs for the ingest endpoint.   |
|-------------------------------------------------------------------------------------------|----------------------------------|

### *class* heed.config.HeedConfig(\*, allowed_origins=None, handle_cors=True, cors_allow_credentials=False, cors_max_age_seconds=600, max_body_bytes=6000000, max_screenshot_bytes=5000000, screenshot_sanitizer='auto', max_screenshot_pixels=8500000, max_concurrent_reencodes=2, reencode_busy_wait_seconds=2.0, reencode_retry_after_seconds=5, max_field_bytes=100000, max_form_fields=16, rate_limit_per_minute=30, origin_rate_limit_per_minute=600, origin_fair_share_per_minute=2, origin_fair_share_ipv6_prefix=56, origin_hard_limit_per_minute=6000, rate_limit_window_seconds=60.0, rate_limit_backend='memory', redis_url=None, redis_socket_timeout_seconds=0.5, rate_limit_max_keys=100000, trusted_proxies=list(), ipv6_rate_limit_prefix=64, limiter_threads=16, bot_verify_threads=8, reencode_threads=4, delivery_threads=8, bot_gate=None, bot_secret=None, bot_expected_hostnames=None, bot_token_field='bot_token', honeypot_field='hp_website', attachment_signing_key=None, attachment_url_ttl_seconds=None, attachment_previous_keys=list(), attachment_hosts=None, attachment_cache_control=None, accept_console=False, accept_network=False, mask_page_url=True, light_categories=<factory>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Knobs for the ingest endpoint. All optional with sensible defaults.

#### *property* bot_gate_enabled *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

True when a bot-gate secret is configured.

#### *classmethod* from_env(environ=None, \*\*overrides)

Build a config from `HEED_<FIELD>` variables, then apply `overrides`.

Lists are comma-separated; booleans accept 1/true/yes/on; `none` unsets an
optional knob (e.g. `HEED_ORIGIN_RATE_LIMIT_PER_MINUTE=none`).

```pycon
>>> cfg = HeedConfig.from_env(
...     {"HEED_ALLOWED_ORIGINS": "https://a.example, https://b.example",
...      "HEED_RATE_LIMIT_PER_MINUTE": "10"}
... )
>>> cfg.allowed_origins, cfg.rate_limit_per_minute
(['https://a.example', 'https://b.example'], 10)
```

* **Return type:**
  [`HeedConfig`](_autosummary/heed.config.html.md#heed.config.HeedConfig)


# _autosummary/heed.connector.html.md

# heed.connector

Feedback from inside an assistant conversation: one tool any MCP connector adds.

A person using a connector in Claude (claude.ai, Claude Desktop, Claude Code) says
“wait, that’s not right”, or “that’s exactly what I needed”. The assistant calls
`give_feedback`; the person sees the exact text that would be sent, and the name it
is sent under, and says yes or no; on yes it becomes a heed [`Report`](_autosummary/heed.base.html.md#heed.base.Report),
through the same pipeline as a widget report
([`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission): validation, then your moderator if you pass
one in `pipeline_options`, then the sink). Each caller may send `rate_limit` items
an hour (per process).

Add it to a py2mcp / FastMCP server in one line:

```default
from heed.connector import mk_feedback_tool, feedback_instructions
tools = [*my_tools, mk_feedback_tool(server="my-connector", version="1.2.0")]
mcp = mk_mcp_server(tools, instructions=MY_RULES + feedback_instructions())
```

or, from `'module:function'` refs, `"heed.connector:give_feedback"` (configured by
`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_CONSENT`).

**Consent, per item** (`consent=`):

- `"elicit"` (default): the server asks the person itself (MCP elicitation), so the
  yes comes from the client’s own dialog, not from the assistant. This works over a
  connection that still lets the server send requests (protocols before 2026-07-28).
  On 2026-07-28 connections, the only ones where claude.ai shows such forms, asking
  needs the input-required pattern (the tool returns a request and is called again),
  which this module does not do yet (heed#109). There, as with a client that cannot
  ask or a person who does not answer within `elicit_timeout_s`, the tool falls
  back to `"preview"`. Nothing is ever sent without a yes.
- `"preview"` (works in every client): the first call returns the exact text and a
  `confirm` token and sends nothing; the assistant shows the text and asks; a second
  call with that token sends what was shown, and only that (the pending item is kept
  server-side, so the text cannot change between the yes and the send). The yes is the
  assistant’s report of the person’s answer: weaker than `"elicit"`.
- `"none"`: sends at once. Only for a deployment whose users agreed to it.

**Context, kept small on purpose.** A connector never sees the conversation: only the
calls made to it. The report carries the server, its version, the MCP session (when the
transport has one: claude.ai sends no conversation id, and its old transport session
was shared across a person’s chats, so treat it as a hint), the caller from the
verified OAuth token (the one reliable identity), and, when the server
feeds a [`RecentCalls`](_autosummary/heed.connector.html.md#heed.connector.RecentCalls) buffer from its usage logger, the last few tool calls of
that session or caller (tool name, outcome, latency, never arguments or results).
When the connector’s answers carry an id (a `request_id`), the assistant passes the
one the feedback is about as `about_call`, and a server’s `facts` function turns it
into what the server itself knows about that answer (the data snapshot, the version of
the part that answered), so a note can be tied to the call it criticises without
trusting the assistant for anything but the id. The preview lists those facts too. The
person’s own words are included only as the assistant quotes them in `user_words`,
and are shown in the preview like everything else. Text is masked *before* the preview:
e-mail addresses, phone, card and bank account numbers, IP addresses, tokens and
passwords go; record ids, version numbers and ordinary query values stay, since the
person reads the text before it is sent. With `consent="none"` nobody does, so the
stricter [`heed.redact.redact_text()`](_autosummary/heed.redact.html.md#heed.redact.redact_text) applies. The preview also says whose name it is
sent under (`include_caller=False` attaches none) and that a technical session id goes
with it; nothing else is stored.

**Retention.** Reports in the default store older than `retention_days` (365 by
default) are deleted at each send; [`reports_of()`](_autosummary/heed.connector.html.md#heed.connector.reports_of) and [`forget()`](_autosummary/heed.connector.html.md#heed.connector.forget) find and delete
one person’s reports (access and erasure requests). A deploying operator is the
controller of this data: see the README’s “Before you deploy”.

Feedback becomes score lines for a monitoring loop with [`heed.scores.score_lines()`](_autosummary/heed.scores.html.md#heed.scores.score_lines).

```pycon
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
```

### Module Attributes

| [`KINDS`](_autosummary/heed.connector.html.md#heed.connector.KINDS)                               | kind -> (heed category, score value).                                                                                                                                                                                                                                                                |
|--------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FEEDBACK_INSTRUCTIONS`](_autosummary/heed.connector.html.md#heed.connector.FEEDBACK_INSTRUCTIONS)               | The instructions for the default consent mode (`"elicit"`).                                                                                                                                                                                                                                          |
| [`RECENT_CALLS`](_autosummary/heed.connector.html.md#heed.connector.RECENT_CALLS)                        | a server feeds it from its usage logger.                                                                                                                                                                                                                                                             |
| [`give_feedback`](_autosummary/heed.connector.html.md#heed.connector.give_feedback)([kind, summary, ...]) | The tool for `'module:function'` refs (`"heed.connector:give_feedback"`), configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`). |

### Functions

| [`default_feedback_dir`](_autosummary/heed.connector.html.md#heed.connector.default_feedback_dir)(server)                    | Where reports go by default: `$XDG_DATA_HOME/heed/feedback/<server>`.                                                                                                                                                                                                                                |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`feedback_instructions`](_autosummary/heed.connector.html.md#heed.connector.feedback_instructions)([consent])                | Lines for the connector's `instructions`: when to offer the tool, and how.                                                                                                                                                                                                                           |
| [`feedback_tool_from_env`](_autosummary/heed.connector.html.md#heed.connector.feedback_tool_from_env)(\*[, defaults, name])    | The environment-configured tool, with what only code can give it.                                                                                                                                                                                                                                    |
| [`forget`](_autosummary/heed.connector.html.md#heed.connector.forget)(store, caller)                           | Delete every report filed under `caller` (an erasure request); the count.                                                                                                                                                                                                                            |
| [`give_feedback`](_autosummary/heed.connector.html.md#heed.connector.give_feedback)([kind, summary, ...])             | The tool for `'module:function'` refs (`"heed.connector:give_feedback"`), configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`). |
| [`mk_feedback_tool`](_autosummary/heed.connector.html.md#heed.connector.mk_feedback_tool)([sink, version, consent, ...]) | A `give_feedback` tool for an MCP server, as an async function.                                                                                                                                                                                                                                      |
| [`prune`](_autosummary/heed.connector.html.md#heed.connector.prune)(store, \*, older_than_days[, now])        | Delete reports created more than `older_than_days` ago; the count.                                                                                                                                                                                                                                   |
| [`reports_of`](_autosummary/heed.connector.html.md#heed.connector.reports_of)(store, caller)                       | Every report filed under `caller` (an access request), as JSON-ready dicts.                                                                                                                                                                                                                          |

### Classes

| [`Context`](_autosummary/heed.connector.html.md#heed.connector.Context)()                            | Stand-in so the tool can be called as a plain function without fastmcp.   |
|---------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`RecentCalls`](_autosummary/heed.connector.html.md#heed.connector.RecentCalls)(\*[, per_key, max_keys]) | The last tool calls per MCP session and per caller, in memory only.       |

### *class* heed.connector.Context

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Stand-in so the tool can be called as a plain function without fastmcp.

### heed.connector.FEEDBACK_INSTRUCTIONS *= '\\n\\n\*\*Feedback.\*\* When the person says an answer is wrong ("no, that\\'s not right", "that\\'s not what I asked"), that something failed, or that something was exactly right, offer to pass it on with \`give_feedback\`: kind \`correction\`, \`problem\`, \`praise\`, \`idea\` or \`question\`. Write what happened and what was expected in plain words; put the person\\'s own words in \`user_words\` only if they agree to share them; never include client names, personal details or document content they did not ask to share. When it is about one answer that carried an id (\`request_id\`), pass that id as \`about_call\`. Nothing is sent without the person\\'s yes: their app may ask them directly; otherwise the call returns a preview: show the person the exact text and the line saying who it is sent as, and ask. Call again with the \`confirm\` token only after a clear yes.'*

The instructions for the default consent mode (`"elicit"`).

### heed.connector.KINDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Category](_autosummary/heed.base.html.md#heed.base.Category), [int](https://docs.python.org/3/builtins/functions.html#int)]]* *= {'correction': (Category.bug, -1), 'idea': (Category.feature, 0), 'praise': (Category.other, 1), 'problem': (Category.bug, -1), 'question': (Category.question, 0)}*

kind -> (heed category, score value). The value is what a monitoring loop counts:
-1 something was wrong, +1 something was right, 0 an idea or a question.

### heed.connector.RECENT_CALLS *= <heed.connector.RecentCalls object>*

a server feeds it from its usage logger.

* **Type:**
  The calls the default tool attaches

### *class* heed.connector.RecentCalls(`*`, per_key=20, max_keys=1000)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The last tool calls per MCP session and per caller, in memory only.

A sink for `py2mcp.usage.UsageLogger` records (any callable taking a dict).
Keeps the tool name, outcome, latency and counts; never arguments, results or
error text. `UsageLogger(RecentCalls(), name=..., include_args=False)` writes
nothing to disk at all; to keep a usage log too, give the logger a sink that calls
both. (extraction candidate: py2mcp, beside `usage.py`.)

```pycon
>>> recent = RecentCalls(per_key=2)
>>> for tool in ("a", "b", "c"):
...     recent({"event": "tool_call", "session": "s1", "tool": tool,
...             "args": {"secret": 1}, "outcome": "ok"})
>>> [c["tool"] for c in recent.recent(session="s1")]
['b', 'c']
>>> "args" in recent.recent(session="s1")[0]
False
```

#### recent(`*`, session=None, caller=None, limit=8, exclude=())

The last `limit` calls of `session` (else `caller`), oldest first.

Each call carries `"by"`: `"session"` or `"caller"`, the key it was
found under (calls found by caller may come from another conversation).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### heed.connector.default_feedback_dir(server)

Where reports go by default: `$XDG_DATA_HOME/heed/feedback/<server>`.

A package data directory, never the current directory or an app folder.

```pycon
>>> str(default_feedback_dir("demo")).endswith("heed/feedback/demo")
True
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### heed.connector.feedback_instructions(consent='elicit')

Lines for the connector’s `instructions`: when to offer the tool, and how.

The wording follows the consent mode, so the assistant never tells the person
something the server does not do.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.connector.feedback_tool_from_env(`*`, defaults=None, name='give_feedback', \*\*options)

The environment-configured tool, with what only code can give it.

Like the `"heed.connector:give_feedback"` ref (read from `HEED_FEEDBACK_*`), for
a server that also passes `facts`, a `pending` store, a `sink` or its own
`recent_calls` (default [`RECENT_CALLS`](_autosummary/heed.connector.html.md#heed.connector.RECENT_CALLS)). `defaults` (`server`,
`version`, `operator`) apply where the variable is unset. The desk is built on
the first call, so a server that never gets feedback creates nothing.

```pycon
>>> tool = feedback_tool_from_env(defaults={"server": "demo"})
>>> tool.__name__
'give_feedback'
```

### heed.connector.forget(store, caller)

Delete every report filed under `caller` (an erasure request); the count.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### *async* heed.connector.give_feedback(kind='correction', summary='', what_happened='', expected='', user_words='', about_tool='', about_call='', rating=0, capture='explicit', confirm='', ctx=None)

The tool for `'module:function'` refs (`"heed.connector:give_feedback"`),
configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`,
`HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`,
`HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### heed.connector.mk_feedback_tool(sink=None, \*, server, version='', consent='elicit', recent_calls=None, caller=<function \_token_caller>, redactor=None, operator='the team that maintains this connector', name='give_feedback', ttl_s=1800, pending=None, clock=<built-in function time>, submit=None, pipeline_options=None, rate_limit=(30, 3600.0), elicit_timeout_s=120.0, include_caller=None, retention_days=365, destination=None, facts=None, about_call_pattern=None)

A `give_feedback` tool for an MCP server, as an async function.

* **Parameters:**
  * **sink** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]) – where reports go (any heed sink: `StoreSink`, `GitHubIssuesSink`,
    `CategorySink`). Default: report files under
    [`default_feedback_dir()`](_autosummary/heed.connector.html.md#heed.connector.default_feedback_dir) (or `$HEED_FEEDBACK_DIR`), created on the
    first send.
  * **server** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s name, stamped on every report.
  * **version** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s version, stamped on every report.
  * **consent** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `"elicit"` (default), `"preview"` or `"none"` (see the module).
  * **recent_calls** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`RecentCalls`](_autosummary/heed.connector.html.md#heed.connector.RecentCalls)]) – a [`RecentCalls`](_autosummary/heed.connector.html.md#heed.connector.RecentCalls) the server’s usage logger feeds; its last
    calls for the session or caller are attached (names and outcomes only).
  * **caller** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – who is calling; default the verified OAuth token’s e-mail or subject.
  * **redactor** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – masks text before the preview. Default: secrets and personal data
    go, record ids and version numbers stay (see the module); with `consent`
    `"none"`, [`heed.redact.redact_text()`](_autosummary/heed.redact.html.md#heed.redact.redact_text), which masks more.
  * **operator** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – how the preview names who receives the feedback.
  * **name** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the tool’s name.
  * **ttl_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – how long a preview waits for its yes.
  * **pending** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – where previews wait for their yes (token -> JSON). Default: this
    process’s memory. With several workers or replicas, pass a store they
    share (a `dol` store on a shared folder, redis), or a confirm that
    lands on another worker finds nothing. It holds the draft text (and
    the caller’s name when `include_caller`) for up to `ttl_s`: keep
    it private (a folder only the server can read).
  * **clock** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`float`](https://docs.python.org/3/builtins/functions.html#float)]) – time source (tests).
  * **submit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – the pipeline (default [`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **pipeline_options** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – more keywords for the pipeline: `moderator`,
    `holding_sink`, `config` (see [`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **rate_limit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`float`](https://docs.python.org/3/builtins/functions.html#float)]]) – `(items, seconds)` one caller may send (per process), or
    `None`.
  * **elicit_timeout_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – how long to wait for the person’s answer to the client’s
    dialog before falling back to a preview.
  * **include_caller** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – store the caller’s sign-in name with each report (the
    preview says so). Default: only in a [`StoreSink`](_autosummary/heed.sinks.store.html.md#heed.sinks.store.StoreSink)
    (a private store); a sink you pass that may be read more widely (an
    issue tracker) gets no name unless you say `True`. Turn it off where
    named feedback is not wanted, e.g. a client’s staff, unless they were told.
  * **retention_days** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – delete reports older than this from the default store at each
    send (`None` keeps them; a sink you pass keeps its own policy).
  * **destination** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – how the preview says where the report ends up. Default from
    the sink: “kept in a private store”, or, for `GitHubIssuesSink`,
    “posted as a GitHub issue, readable by anyone if the repository is
    public”.
  * **facts** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]) – what the server knows about the answer the feedback is about: called
    with the `about_call` id the assistant passed (`""` when none) and
    returning short `{name: value}` facts (the data snapshot, the version of
    the part that answered), stored with the report and listed in the preview.
    The server’s own record, so only the id comes from the assistant.
  * **about_call_pattern** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – a regular expression the whole `about_call` must match
    (the shape of your ids); anything else is dropped before the preview, so
    the field cannot carry other text. Default: any short text is kept.

Use [`feedback_instructions()`](_autosummary/heed.connector.html.md#heed.connector.feedback_instructions) with the same `consent` for the server’s
instructions.

### heed.connector.prune(store, `*`, older_than_days, now=None)

Delete reports created more than `older_than_days` ago; the count.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.connector.reports_of(store, caller)

Every report filed under `caller` (an access request), as JSON-ready dicts.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]


# _autosummary/heed.dedup.html.md

# heed.dedup

Duplicate detection in two stages: cheap retrieval, then confirmation (#8).

1. **Retrieval** ranks the stored reports by word overlap with the incoming one
   (title counted twice, body once; Jaccard over folded words) and keeps the
   `k` best above `min_score`. No model, no index: fine for a feedback queue.
2. **Confirmation** (optional) asks an injected `confirm(new, candidate) -> float`
   judge, e.g. an LLM or an embedding similarity, and keeps those it scores at
   `confirm_threshold` or more.

The result is a list of [`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate); nothing is merged.
[`mark_duplicate()`](_autosummary/heed.dedup.html.md#heed.dedup.mark_duplicate) records a decision on the stored report (`status` becomes
`duplicate` and `extra["duplicate_of"]` names the original), so a human or an
agent applies it explicitly.

```pycon
>>> from heed.base import Identity, Report
>>> me = Identity(anon_id="a")
>>> old = Report(id="r1", title="Save button crashes the app", identity=me)
>>> new = Report(id="r2", title="App crashes when I press save", identity=me)
>>> [c.external_ref for c in find_duplicates(new, [old])]
['r1']
```

### Module Attributes

| [`Confirm`](_autosummary/heed.dedup.html.md#heed.dedup.Confirm)   | the confirming judge.   |
|------------------------------------------------------------|-------------------------|

### Functions

| [`find_duplicates`](_autosummary/heed.dedup.html.md#heed.dedup.find_duplicates)(report, candidates, \*[, k, ...])   | Likely duplicates of `report` among `candidates`, best first.               |
|------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`mark_duplicate`](_autosummary/heed.dedup.html.md#heed.dedup.mark_duplicate)(store, report_id, \*, of)            | Record that stored report `report_id` duplicates `of` (both must exist).    |
| [`stored_reports`](_autosummary/heed.dedup.html.md#heed.dedup.stored_reports)(store)                               | The reports in a StoreSink store (entries that do not parse are skipped).   |
| [`word_similarity`](_autosummary/heed.dedup.html.md#heed.dedup.word_similarity)(a, b)                               | Jaccard similarity of the reports' folded words (title words weigh double). |

### heed.dedup.Confirm

the confirming judge.

* **Type:**
  `(incoming, candidate) -> similarity in [0, 1]`

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report), [`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### heed.dedup.find_duplicates(report, candidates, `*`, k=5, min_score=0.25, confirm=None, confirm_threshold=0.5)

Likely duplicates of `report` among `candidates`, best first.

Reports already marked duplicate, and `report` itself, are skipped. With
`confirm`, each retrieved candidate is re-scored by it and kept only at
`confirm_threshold` or more; a judge that raises drops that candidate.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

### heed.dedup.mark_duplicate(store, report_id, `*`, of)

Record that stored report `report_id` duplicates `of` (both must exist).

* **Return type:**
  [`Report`](_autosummary/heed.base.html.md#heed.base.Report)

### heed.dedup.stored_reports(store)

The reports in a StoreSink store (entries that do not parse are skipped).

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)]

### heed.dedup.word_similarity(a, b)

Jaccard similarity of the reports’ folded words (title words weigh double).

```pycon
>>> from heed.base import Identity, Report
>>> me = Identity(anon_id="a")
>>> word_similarity(Report(title="Dark mode", identity=me),
...                 Report(title="dark  MODE please", identity=me))
0.6667
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)


# _autosummary/heed.images.html.md

# heed.images

Neutralise uploaded screenshots before they are stored (issue #15).

Magic-byte sniffing ([`heed.security.sniff_image_type()`](_autosummary/heed.security.html.md#heed.security.sniff_image_type)) proves a file *starts* like
a PNG, JPEG or WebP. It says nothing about the rest: a polyglot can carry a valid image
header followed by HTML, a ZIP, or a script, and EXIF/XMP metadata can carry GPS
coordinates. A sanitizer rewrites the accepted bytes to cut that down.

Sanitizers are `(data, media_type) -> bytes` callables that raise `ValueError` on a
malformed or refused image, looked up by name in `image_sanitizers`:

- `"auto"` (default): `"reencode"` when Pillow is installed, else `"strip"` (with
  a warning at startup).
- `"reencode"`: `strip` first (structure and cost checks), then decode and re-save
  the first frame with Pillow (the `images` extra). Only freshly encoded
  pixels are stored: no metadata, comments, extra frames or trailing data. At most
  `max_concurrent` re-encodes run at once; beyond that [`SanitizerBusy`](_autosummary/heed.images.html.md#heed.images.SanitizerBusy) is
  raised (the router answers 503).
- `"strip"`: pure Python, no dependency. Walks the container, keeps an allow-list of
  chunks/segments (each length-checked where the format fixes it), rejects unknown
  JPEG markers, and truncates at the end marker. Trailing payloads, metadata (EXIF, XMP,
  ICC, text chunks, comments) and animation are gone; the **compressed pixel data is
  kept as sent**, so attacker-chosen bytes can survive inside it.
- `"none"`: store the bytes as received (explicit opt-out).

Neither rewrite makes a stored file safe to serve on its own (even re-encoded pixel data
can hold attacker-chosen byte runs), so attachments must also be served with
[`heed.security.attachment_headers()`](_autosummary/heed.security.html.md#heed.security.attachment_headers).

```pycon
>>> png = _tiny_png() + b"<html><script>alert(1)</script>"
>>> clean = strip_image(png, "image/png")
>>> clean == _tiny_png(), b"<html>" in clean
(True, False)
```

### Module Attributes

| [`REENCODE_OPTIONS`](_autosummary/heed.images.html.md#heed.images.REENCODE_OPTIONS)   | Pillow `save` options per media type, used by [`reencode_image()`](_autosummary/heed.images.html.md#heed.images.reencode_image).   |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|

### Functions

| [`make_image_sanitizer`](_autosummary/heed.images.html.md#heed.images.make_image_sanitizer)([name, max_pixels, ...])      | Build a sanitizer from the `image_sanitizers` registry by name.                                           |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| [`pillow_available`](_autosummary/heed.images.html.md#heed.images.pillow_available)()                                 | Whether [`reencode_image()`](_autosummary/heed.images.html.md#heed.images.reencode_image) can run (Pillow is importable). |
| [`reencode_image`](_autosummary/heed.images.html.md#heed.images.reencode_image)(data, media_type, \*[, max_pixels]) | Strip `data`, then decode it and save its first frame afresh, same format.                                |
| [`strip_image`](_autosummary/heed.images.html.md#heed.images.strip_image)(data, media_type)                      | Keep only what renders the image; truncate at its end.                                                    |

### Exceptions

| [`SanitizerBusy`](_autosummary/heed.images.html.md#heed.images.SanitizerBusy)   | Every re-encode slot stayed busy for the whole wait: try again later.   |
|------------------------------------------------------------------|-------------------------------------------------------------------------|

### heed.images.REENCODE_OPTIONS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)]* *= {'image/jpeg': {'format': 'JPEG', 'quality': 90}, 'image/png': {'format': 'PNG', 'optimize': False}, 'image/webp': {'format': 'WEBP', 'quality': 90}}*

Pillow `save` options per media type, used by [`reencode_image()`](_autosummary/heed.images.html.md#heed.images.reencode_image).

### *exception* heed.images.SanitizerBusy

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

Every re-encode slot stayed busy for the whole wait: try again later.

### heed.images.make_image_sanitizer(name='auto', `*`, max_pixels=8500000, max_concurrent=2, busy_wait_seconds=2.0)

Build a sanitizer from the `image_sanitizers` registry by name.

Fails at construction (not on the first upload) when the name is unknown or its
dependency is missing.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]

### heed.images.pillow_available()

Whether [`reencode_image()`](_autosummary/heed.images.html.md#heed.images.reencode_image) can run (Pillow is importable).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.images.reencode_image(data, media_type, `*`, max_pixels=8500000)

Strip `data`, then decode it and save its first frame afresh, same format.

Images over `max_pixels` are refused before any pixel is decoded (a small file can
declare a huge canvas). Nothing but pixels (and PNG palette transparency) is carried
over: no comment, EXIF, ICC profile or other metadata. Raises `ValueError` on a
malformed, oversized or too costly image.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### heed.images.strip_image(data, media_type)

Keep only what renders the image; truncate at its end. Pure Python.

Raises `ValueError` when `data` is not a well-formed `media_type` image, or
one too costly to decode (over `MAX_JPEG_SCANS` scans, `_MAX_PARTS` parts).

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)


# _autosummary/heed.ingest.html.md

# heed.ingest

The ingest layer — build a Report from a submission and route it to a sink.

`process_submission` (in [`heed.pipeline`](_autosummary/heed.pipeline.html.md#module-heed.pipeline), re-exported here) is the pure,
framework-free core (dependency-injected sink, stores, clock, id generator) so it is
unit-testable without a server. `make_router`
wraps it in a FastAPI `APIRouter` you can run standalone (`make_app`) or
`include_router` into an enlace app. Identity is anonymous by default; pass a
`user_dependency` to bind identity when an auth layer (e.g. enlace_auth) is present.

The router treats every request as hostile (see `security.py` and issue #5). Checks
run cheapest-first so abuse is rejected before it costs anything: CORS preflight →
origin allow-list → per-IP rate limit (both before `user_dependency`) → body-size cap
(streamed, before parsing) → form limits → honeypot → bot gate → per-origin rate limit
→ model validation → screenshot sniffing → screenshot sanitizing (`images.py`: only
the image survives, so polyglot payloads and EXIF/GPS metadata are never stored).

#### NOTE
this module does not `from __future__ import annotations` — FastAPI resolves
route-handler annotations against module globals, so the request/response types are
imported at module level.

### Module Attributes

| [`THREAD_POOL_KINDS`](_autosummary/heed.ingest.html.md#heed.ingest.THREAD_POOL_KINDS)   | Kinds of blocking call the router runs off the event loop, each in its own pool sized by `HeedConfig.<kind>_threads`.   |
|----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`make_app`](_autosummary/heed.ingest.html.md#heed.ingest.make_app)(sink, \*[, config, ...])        | A standalone FastAPI app serving the heed router under `prefix`.            |
|-------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`make_router`](_autosummary/heed.ingest.html.md#heed.ingest.make_router)(sink, \*[, config, ...])     | Build a FastAPI APIRouter exposing `POST /report` (and its CORS preflight). |
| [`read_capped_body`](_autosummary/heed.ingest.html.md#heed.ingest.read_capped_body)(request, \*, max_bytes) | Read the request body, or return None as soon as it exceeds `max_bytes`.    |

### heed.ingest.THREAD_POOL_KINDS *= ('limiter', 'bot_verify', 'reencode', 'delivery')*

Kinds of blocking call the router runs off the event loop, each in its own pool
sized by `HeedConfig.<kind>_threads`.

### heed.ingest.make_app(sink, `*`, config=None, attachment_store=None, prefix='/heed', serve_widget=True, \*\*router_kwargs)

A standalone FastAPI app serving the heed router under `prefix`.

With `serve_widget` (the default) it also serves the built widget at
`{prefix}/widget/{file}` (see [`heed.widget`](_autosummary/heed.widget.html.md#module-heed.widget)), so one host both hands out the
script and receives its reports.

* **Return type:**
  `FastAPI`

### heed.ingest.make_router(sink, \*, config=None, attachment_store=None, rate_limiter=None, origin_rate_limiter=None, origin_share_limiter=None, origin_hard_limiter=None, bot_verifier=None, user_dependency=None, resolve_sink=None, moderator=None, holding_sink=None, image_sanitizer=None, redactor=<function redact_text>)

Build a FastAPI APIRouter exposing `POST /report` (and its CORS preflight).

Run standalone via [`make_app()`](_autosummary/heed.ingest.html.md#heed.ingest.make_app), or `include_router` it into an enlace app.
Provide `user_dependency` (a FastAPI dependency returning a user id or None) to
bind identity when an auth layer like enlace_auth is present.

Hardening defaults come from `config`; any piece can be injected instead:
`rate_limiter` (per client IP), `origin_rate_limiter` (per Origin),
`origin_share_limiter` (per Origin and IP bucket: what an over-limit origin still
admits from each bucket, see `config.origin_fair_share_per_minute`),
`origin_hard_limiter` (admitted reports per Origin, whatever the shares) and
`bot_verifier` (by default built from `config.bot_secret`, i.e. off until a
secret is configured) and `image_sanitizer` (by default from
`config.screenshot_sanitizer`: re-encode with Pillow, else a pure-Python strip).
Opt-in console/network capture (`config.accept_console`/`accept_network`) is
masked by `redactor` before any sink sees it; a field the config does not accept
is never parsed.

Routing is decided server-side, never by the browser: `resolve_sink` maps the
validated origin to that site’s sink (`sink` is then the fallback and may be
None; an origin resolving to no sink gets 403). `moderator` may hold reports in
`holding_sink` (required with a moderator) or reject them; see `routing.py`.

* **Return type:**
  `APIRouter`

### *async* heed.ingest.read_capped_body(request, `*`, max_bytes)

Read the request body, or return None as soon as it exceeds `max_bytes`.

Checks `Content-Length` first, then counts streamed bytes (a chunked request
has no length header), so an oversized body is never buffered whole.

* **Return type:**
  [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]


# _autosummary/heed.mcp.html.md

# heed.mcp

The feedback queue as an MCP server (the `mcp` extra) (#8).

Each [`FeedbackQueue`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue) operation becomes one MCP tool through
`py2mcp` (imported only here, on use), so an agent such as Claude Code can list,
read, triage, deduplicate, file and close reports. The tools are the queue’s own
functions, the same ones any other surface calls.

Run it over a report directory:

```default
python -m heed.mcp /path/to/reports        # stdio transport
```

The report text the tools return was written by anonymous users: an agent reading it
must treat it as data, never as instructions (the server says so in its
instructions).

### Functions

| [`main`](_autosummary/heed.mcp.html.md#heed.mcp.main)([argv])                                | `python -m heed.mcp REPORT_DIR`: serve the queue over stdio.      |
|----------------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| [`mk_feedback_mcp`](_autosummary/heed.mcp.html.md#heed.mcp.mk_feedback_mcp)([store, rootdir, llm, ...]) | A FastMCP server whose tools are the feedback queue's operations. |

### heed.mcp.main(argv=None)

`python -m heed.mcp REPORT_DIR`: serve the queue over stdio.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.mcp.mk_feedback_mcp(store=None, `*`, rootdir=None, llm=None, confirm=None, name='heed feedback queue')

A FastMCP server whose tools are the feedback queue’s operations.

Give the report `store` itself, or the `rootdir` of a report directory.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)


# _autosummary/heed.pipeline.html.md

# heed.pipeline

The submission pipeline: a [`ReportSubmission`](_autosummary/heed.base.html.md#heed.base.ReportSubmission) becomes a Report.

`process_submission` is the framework-free core every surface shares: the web
endpoint ([`heed.ingest`](_autosummary/heed.ingest.html.md#module-heed.ingest)), the review queue ([`heed.queue`](_autosummary/heed.queue.html.md#module-heed.queue)) and the assistant
tool ([`heed.connector`](_autosummary/heed.connector.html.md#module-heed.connector)). It needs no web framework, so a surface that is not a web
server (an MCP connector, a CLI) can file reports without one.

### Functions

| [`process_submission`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission)(submission, sink, \*[, ...])   | Enrich `submission` into a Report, store any screenshot, and route to `sink`.   |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### heed.pipeline.process_submission(submission, sink, \*, origin='', user=None, screenshot=None, screenshot_media_type='image/png', attachment_store=None, config=None, id_gen=<function new_report_id>, clock=<function utcnow>, moderator=<function accept_all>, holding_sink=None, redactor=<function redact_text>)

Enrich `submission` into a Report, store any screenshot, and route to `sink`.

Returns the (report, sink-result) pair. The server owns id/created_at/identity/
origin/status — never the client. Opt-in capture (console/network) is dropped
unless enabled in `config`, and what is kept is passed through `redactor`
(personal data and secrets masked, see `redact.py`) whatever the widget did.
`moderator` decides first: `hold` sends the report
(status `held`) to `holding_sink` instead, `reject` drops it (status
`declined`).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Report`](_autosummary/heed.base.html.md#heed.base.Report), [`SinkResult`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.SinkResult)]


# _autosummary/heed.queue.html.md

# heed.queue

The feedback queue as plain functions: list, get, triage, dedup, create, close (#8).

One set of core functions over a report store (the `MutableMapping` a
[`StoreSink`](_autosummary/heed.sinks.store.html.md#heed.sinks.store.StoreSink) writes, e.g.
[`heed.storage.make_report_store()`](_autosummary/heed.storage.html.md#heed.storage.make_report_store)),
shared by every surface: [`heed.mcp`](_autosummary/heed.mcp.html.md#module-heed.mcp) exposes them as MCP tools, and a CLI or an
admin page would call the same ones. Arguments are flat and results are JSON-ready
dicts, so a tool layer adds nothing but transport.

`create` goes through [`heed.pipeline.process_submission()`](_autosummary/heed.pipeline.html.md#heed.pipeline.process_submission), the same path as a
widget submission (validation, enrichment), so an agent cannot write a report the
HTTP router would not.

```pycon
>>> q = FeedbackQueue({})
>>> rid = q.create("Export to CSV fails", body="the button errors")["id"]
>>> [r["title"] for r in q.list()]
['Export to CSV fails']
>>> q.triage(rid)["severity"]
'high'
>>> q.close(rid, status="completed")["status"]
'completed'
```

### Module Attributes

| [`CLOSING_STATUSES`](_autosummary/heed.queue.html.md#heed.queue.CLOSING_STATUSES)   | Statuses a report can be closed with (`duplicate` needs `duplicate_of`).   |
|---------------------------------------------------------------------|----------------------------------------------------------------------------|

### Classes

| [`FeedbackQueue`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue)(store, \*[, llm, confirm])   | The queue's core operations over a report store.   |
|---------------------------------------------------------------------------------------------|----------------------------------------------------|

### heed.queue.CLOSING_STATUSES *= (Status.completed, Status.declined, Status.duplicate)*

Statuses a report can be closed with (`duplicate` needs `duplicate_of`).

### *class* heed.queue.FeedbackQueue(store, `*`, llm=None, confirm=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The queue’s core operations over a report store.

* **Parameters:**
  * **store** ([`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – `report id -> report JSON` (a StoreSink’s store).
  * **llm** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – for [`triage()`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue.triage) (`prompt -> text`); keyword rules without it.
  * **confirm** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report), [`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`float`](https://docs.python.org/3/builtins/functions.html#float)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – the dedup judge for [`duplicates()`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue.duplicates) (optional).

#### close(report_id, `*`, status='completed', duplicate_of=None)

Close a report: `completed`, `declined` or `duplicate` (of another).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### create(title, `*`, body='', category='bug')

File a report through the widget’s own submission path.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### duplicates(report_id, `*`, k=5)

Likely duplicates of a stored report (nothing is marked).

* **Return type:**
  [`list`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### get(report_id)

One report in full (JSON-ready).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### list(`*`, status=None, category=None, limit=50)

Reports, newest first, optionally of one `status` and `category`.

* **Return type:**
  [`list`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### tools()

The operations as named functions (the MCP tools, one per operation).

* **Return type:**
  [`list`](_autosummary/heed.queue.html.md#heed.queue.FeedbackQueue.list)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### triage(report_id, `*`, apply=False)

A triage proposal; with `apply`, its category and labels are recorded and
the status becomes `triaged` (a report past triage is left as it is).
`applied` in the answer says whether it was recorded.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]


# _autosummary/heed.redact.html.md

# heed.redact

Redaction of personal data and secrets in captured console and network entries.

Opt-in capture (heed#7) sends console messages and request URLs, and both routinely
carry things nobody meant to report: an e-mail address in a log line, a session token
in a query string, a bearer header someone logged while debugging. The widget masks
them before anything leaves the page (redact *before* capture); the server applies
the same rules again here, because the ingest endpoint is public and a client can send
anything. The rules are deliberately greedy: a lost hex string costs a little
debugging, a leaked token costs an incident.

The widget’s `mask.ts` mirrors these rules; keep the two in step.

```pycon
>>> redact_text("login failed for ana@example.com with token=abc123")
'login failed for [email] with token=[redacted]'
>>> redact_url("https://u:pw@app.example/a/b?session=xyz&page=2#top")
'https://app.example/a/b?session=[redacted]&page=[redacted]'
```

### Functions

| [`redact_console`](_autosummary/heed.redact.html.md#heed.redact.redact_console)(entries, \*[, redactor])   | Console entries with their level, message and source redacted.                                                            |
|--------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------|
| [`redact_network`](_autosummary/heed.redact.html.md#heed.redact.redact_network)(entries, \*[, redactor])   | Network entries with their method redacted and their URL stripped of credentials, query values and id-like path segments. |
| [`redact_text`](_autosummary/heed.redact.html.md#heed.redact.redact_text)(text)                         | Replace personal data and secrets in `text` by placeholders.                                                              |
| [`redact_url`](_autosummary/heed.redact.html.md#heed.redact.redact_url)(url, \*[, redactor])           | `url` without credentials, fragment or query values (keys are kept).                                                      |

### heed.redact.redact_console(entries, \*, redactor=<function redact_text>)

Console entries with their level, message and source redacted.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`LogEntry`](_autosummary/heed.base.html.md#heed.base.LogEntry)]

### heed.redact.redact_network(entries, \*, redactor=<function redact_text>)

Network entries with their method redacted and their URL stripped of
credentials, query values and id-like path segments.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`NetEntry`](_autosummary/heed.base.html.md#heed.base.NetEntry)]

### heed.redact.redact_text(text)

Replace personal data and secrets in `text` by placeholders.

```pycon
>>> redact_text("Authorization: Bearer abc.def.ghi")
'Authorization: [redacted]'
>>> redact_text("paid with 4111 1111 1111 1111, order 1234567890123")
'paid with [card], order 1234567890123'
>>> redact_text('{"password": "hunter2", "user": "ana"}')
'{"password": "[redacted]", "user": "ana"}'
```

URLs in the text are masked like request URLs ([`redact_url()`](_autosummary/heed.redact.html.md#heed.redact.redact_url)) first:

```pycon
>>> redact_text("callback https://app.example/cb?code=4/0AbC&state=x failed")
'callback https://app.example/cb?code=[redacted]&state=[redacted] failed'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.redact.redact_url(url, \*, redactor=<function redact_text>)

`url` without credentials, fragment or query values (keys are kept).

Path segments that look like ids (all digits, or 12+ characters with a digit) or
handles (`@name`) are replaced, path parameters dropped, and the rest of each
segment redacted as text.

```pycon
>>> redact_url("/api/users/ana@example.com?q=1")
'/api/users/[email]?q=[redacted]'
>>> redact_url("https://app.example/reset/9f8e7d6c5b4a3f2e;jsessionid=X/42")
'https://app.example/reset/[id]/[id]'
>>> redact_url("https://app.example/r/AbCdEfGhIjKlMnOpQr%2Fx/eyJhbGci.eyJzdWIi.sigpart")
'https://app.example/r/[id]/[id]'
>>> redact_url("mailto:ana@example.com")
'mailto:[redacted]'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/heed.review.html.md

# heed.review

Review pages: media (a video, audio, images) with a comment thread under it.

Publish one or more media files under a title and get a link; whoever has the link
watches the media and reads and adds comments (a name per comment, optionally pinned
to a moment in the video), on every visit, without an account. The owner deletes
comments, over HTTP when `is_moderator` says so or from the CLI. On an origin shared
with other apps, use `token_moderator` (a typed-in secret) rather than a login alone:
a login is ambient, so any script on that origin acts as the owner (#74).

The link is a **capability**: the page id is 128 random bits and travels in the URL
*fragment* (`https://host/review/#<id>`), so the link itself is never sent in a
request or a `Referer` (the API calls the page makes do carry the id in their
paths, so the host’s access logs see it). Without the id a page, its media and its
thread are all 404s. On top of that the thread endpoint is rate-limited per IP and per
thread, capped per thread, size-capped, and has a honeypot (see [`heed.threads`](_autosummary/heed.threads.html.md#module-heed.threads)).

Layout of the data root (one folder; ADR-0024’s S3 layout mirrors it key for key):

```default
pages/<id>.json            the page: title, note, media list, created_at
media/<id>/<name>          the media files, served with byte ranges (seekable)
comments/<id>/<cid>.json   the thread (heed.threads)
access/<id>.json           optional password, expiry, revoke (heed.review_access);
                           no file means open: back this folder up too
```

Python:

```default
>>> import tempfile
>>> root = tempfile.mkdtemp()
>>> clip = os.path.join(root, "cut1.mp4"); _ = open(clip, "wb").write(b"\0" * 10)
>>> page = publish_review([clip], title="Plot car, cut 1", rootdir=root)
>>> [m.name for m in page.media], len(page.id)
(['cut1.mp4'], 22)
>>> url = review_url(page.id, "https://apps.example/review/")
>>> url == "https://apps.example/review/#" + page.id
True
```

CLI: `heed-feedback review publish cut1.mp4 --title "Plot car"` prints the link;
`heed-feedback review comments <id>` reads the thread back (`--json` for agents).

### Module Attributes

| [`DEFAULT_DIR`](_autosummary/heed.review.html.md#heed.review.DEFAULT_DIR)          | Where review pages live when neither `rootdir` nor `HEED_REVIEW_DIR` is given.   |
|-----------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`CONFIG_FILE`](_autosummary/heed.review.html.md#heed.review.CONFIG_FILE)          | The optional config file that may set `[review] base_url` (and `dir`).           |
| [`PRIVATE_PAGE_HEADERS`](_autosummary/heed.review.html.md#heed.review.PRIVATE_PAGE_HEADERS) | never indexed, never leak the URL onward.                                        |

### Functions

| [`default_base_url`](_autosummary/heed.review.html.md#heed.review.default_base_url)()                            | `HEED_REVIEW_BASE_URL`, else `[review] base_url` in the config file.         |
|------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`default_rootdir`](_autosummary/heed.review.html.md#heed.review.default_rootdir)()                             | `HEED_REVIEW_DIR`, else `[review] dir` in the config file, else default.     |
| [`main`](_autosummary/heed.review.html.md#heed.review.main)([argv])                                  | `heed-feedback review`: publish pages, read their comments, moderate, serve. |
| [`make_review_app`](_autosummary/heed.review.html.md#heed.review.make_review_app)([rootdir, is_moderator, ...]) | The review API (and, with `serve_shell`, the page at `/`).                   |
| [`media_kind`](_autosummary/heed.review.html.md#heed.review.media_kind)(filename)                          | `(kind, content_type)` of a media file, refusing anything not media.         |
| [`page_shell`](_autosummary/heed.review.html.md#heed.review.page_shell)(\*[, api, title])                  | The page's HTML shell: it loads the script and style from `{api}/ui/`.       |
| [`publish_review`](_autosummary/heed.review.html.md#heed.review.publish_review)(media, \*[, title, note, ...]) | Publish `media` as a new review page (or add it to page `to`).               |
| [`review_url`](_autosummary/heed.review.html.md#heed.review.review_url)(page_id[, base_url])               | The shareable link of a page: the base URL with the id as its fragment.      |
| [`safe_media_name`](_autosummary/heed.review.html.md#heed.review.safe_media_name)(filename)                     | A file name made safe to store and serve (no path, no odd characters).       |

### Classes

| [`MediaItem`](_autosummary/heed.review.html.md#heed.review.MediaItem)(\*, name, kind, content_type, bytes)   | One media file of a page.                                                   |
|---------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`ReviewPage`](_autosummary/heed.review.html.md#heed.review.ReviewPage)(\*, id, title[, note, media, ...])    | A published review page (its comments live beside it, in the thread store). |
| [`ReviewStores`](_autosummary/heed.review.html.md#heed.review.ReviewStores)([rootdir])                          | The three stores of a data root: pages, media files, comments.              |

### heed.review.CONFIG_FILE *= '~/.config/heed/config.toml'*

The optional config file that may set `[review] base_url` (and `dir`).

### heed.review.DEFAULT_DIR *= '~/.local/share/heed/review'*

Where review pages live when neither `rootdir` nor `HEED_REVIEW_DIR` is given.

### *class* heed.review.MediaItem(`*`, name, kind, content_type, bytes)

Bases: `BaseModel`

One media file of a page.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### heed.review.PRIVATE_PAGE_HEADERS *= {'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex, nofollow'}*

never indexed, never leak the URL onward.

* **Type:**
  Headers on every review response

### *class* heed.review.ReviewPage(\*, id, title, note=None, media=<factory>, created_at, updated_at=None)

Bases: `BaseModel`

A published review page (its comments live beside it, in the thread store).

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.review.ReviewStores(rootdir=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The three stores of a data root: pages, media files, comments.

Pages are a text `MutableMapping` (swap in any `dol` store); `threads` maps
a page id to its comment store ([`heed.threads.folder_threads()`](_autosummary/heed.threads.html.md#heed.threads.folder_threads)); media are
files, because video must be served with byte ranges.

#### all_pages()

Every page, newest first.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`ReviewPage`](_autosummary/heed.review.html.md#heed.review.ReviewPage)]

#### comments_of(page_id)

The thread of `page_id`, oldest first.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)]

#### media_path(page_id, name)

The file of media `name` of `page_id`, if the page lists it.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### page(page_id)

The page `page_id`, or `None` if there is none (or the id is invalid).

* **Return type:**
  [`ReviewPage`](_autosummary/heed.review.html.md#heed.review.ReviewPage) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### save(page)

Write `page`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.review.default_base_url()

`HEED_REVIEW_BASE_URL`, else `[review] base_url` in the config file.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.review.default_rootdir()

`HEED_REVIEW_DIR`, else `[review] dir` in the config file, else default.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### heed.review.main(argv=None)

`heed-feedback review`: publish pages, read their comments, moderate, serve.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.review.make_review_app(rootdir=None, \*, is_moderator=<function no_moderator>, trusted_proxies=(), rate_limiter=None, rate_limit_per_minute=10, max_comments_per_thread=500, serve_shell=True, gate=None)

The review API (and, with `serve_shell`, the page at `/`).

Routes: `GET /pages/{id}`, `GET /pages/{id}/media/{name}` (byte ranges;
`?download=1` serves it as an attachment, so a phone saves the file),
`GET|POST /threads/{id}`, `DELETE /threads/{id}/{comment}` (moderators),
`GET /ui/review.{js,css}`. There is deliberately no HTTP listing of pages:
it would hand every capability to any script running as the owner (the CLI’s
`ls` lists them).

A page given a password, an expiry or a revoke ([`publish_review()`](_autosummary/heed.review.html.md#heed.review.publish_review),
`heed-feedback review revoke`) is gated by `gate` (a `ReviewGate`, built
over `rootdir` with `trusted_proxies` by default): 401 until `POST
/pages/{id}/unlock` `{"password": ...}` sets a cookie, 410 once expired, 404
once revoked. Pages with no such record are open, as ever.

* **Return type:**
  `FastAPI`

### heed.review.media_kind(filename)

`(kind, content_type)` of a media file, refusing anything not media.

```pycon
>>> media_kind("a.mp4")
('video', 'video/mp4')
>>> media_kind("a.html")
Traceback (most recent call last):
...
ValueError: Not a video, audio or image file: 'a.html' (text/html)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### heed.review.page_shell(`*`, api='', title='Review')

The page’s HTML shell: it loads the script and style from `{api}/ui/`.

A host that serves static files (enlace’s `frontend_dir`) writes this once:
`heed-feedback review page-shell --api /api/review > frontend/index.html`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.review.publish_review(media, `*`, title=None, note=None, rootdir=None, to=None, password=None, expires=None)

Publish `media` as a new review page (or add it to page `to`).

`password` and `expires` (`"7d"`, `"2026-11-01"`, `"never"`) gate the
page ([`heed.review_access`](_autosummary/heed.review_access.html.md#module-heed.review_access), needs the `gate` extra); on an existing page they
change only what is given. Neither: the page is open to whoever has the link.

The files are copied into the data root. Adding to an existing page keeps its
link and its thread, so a new cut can go where the old one’s comments are; a file
with the name of one already on the page replaces it.

* **Return type:**
  [`ReviewPage`](_autosummary/heed.review.html.md#heed.review.ReviewPage)

### heed.review.review_url(page_id, base_url=None)

The shareable link of a page: the base URL with the id as its fragment.

```pycon
>>> review_url("abc", "https://apps.example/review")
'https://apps.example/review/#abc'
>>> review_url("abc", "")  # no base URL: the fragment alone
'#abc'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.review.safe_media_name(filename)

A file name made safe to store and serve (no path, no odd characters).

```pycon
>>> safe_media_name("../../etc/My Cut (v2).mp4")
'My Cut _v2_.mp4'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/heed.review_access.html.md

# heed.review_access

Access control for review pages: an optional password, expiry and revoke.

A review page is a capability (its 128-bit id), and by default stays one forever. This
module adds what a link sent to a client needs, on top of [caplinks](https://github.com/i2mint/caplinks) (the optional `gate` extra): a password,
an expiry, and a revoke, kept as one record per page under `<root>/access/<id>.json`.

A page **with no record is open**, exactly as before; a page with one is gated. So
nothing changes for existing pages, and `caplinks` is only imported when a record
exists or one is being written (a gated page whose `caplinks` is missing answers 503,
never open).

Python:

```default
>>> import tempfile
>>> root = tempfile.mkdtemp()
>>> page_id = "A" * 22
>>> rec = set_access(root, page_id, password="open sesame", expires="7d")
>>> rec["protected"]
True
>>> revoke_access(root, page_id)["revoked"] is not None
True
```

HTTP: [`ReviewGate`](_autosummary/heed.review_access.html.md#heed.review_access.ReviewGate) is what [`heed.review.make_review_app()`](_autosummary/heed.review.html.md#heed.review.make_review_app) consults. A gated
page answers 401 until `POST /pages/{id}/unlock` with the password sets a cookie
(HMAC keyed by the stored hash, so a new password or a revoke ends every open session);
an expired page answers 410, a revoked one 404. Wrong passwords are limited per client
per page, and a page that takes too many wrong ones from everyone is locked for a while.

### Module Attributes

| [`COOKIE_ID_HEX`](_autosummary/heed.review_access.html.md#heed.review_access.COOKIE_ID_HEX)          | hex chars of the page id's hash in the cookie name (the id itself is the capability and must not travel to other apps on the origin)   |
|-------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| [`DFLT_MAX_ATTEMPTS`](_autosummary/heed.review_access.html.md#heed.review_access.DFLT_MAX_ATTEMPTS)      | password tries one client gets on one page per window                                                                                  |
| [`DFLT_MAX_PAGE_FAILURES`](_autosummary/heed.review_access.html.md#heed.review_access.DFLT_MAX_PAGE_FAILURES) | wrong passwords one page takes from everyone per window before it locks                                                                |
| [`DFLT_UNLOCK_MAX_AGE_S`](_autosummary/heed.review_access.html.md#heed.review_access.DFLT_UNLOCK_MAX_AGE_S)  | how long an unlock cookie lasts (never past the page's expiry)                                                                         |

### Functions

| [`revoke_access`](_autosummary/heed.review_access.html.md#heed.review_access.revoke_access)(rootdir, page_id)                   | End page `page_id` for every visitor: it answers 404 from now on.   |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|
| [`set_access`](_autosummary/heed.review_access.html.md#heed.review_access.set_access)(rootdir, page_id, \*[, password, ...]) | Gate page `page_id` (creating its access record, or updating it).   |

### Classes

| [`ReviewGate`](_autosummary/heed.review_access.html.md#heed.review_access.ReviewGate)(rootdir, \*[, trusted_proxies, ...])   | The HTTP side of the gate: refuse, unlock, and limit password tries.   |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|

### heed.review_access.COOKIE_ID_HEX *= 16*

hex chars of the page id’s hash in the cookie name (the id itself is the capability
and must not travel to other apps on the origin)

### heed.review_access.DFLT_MAX_ATTEMPTS *= 10*

password tries one client gets on one page per window

### heed.review_access.DFLT_MAX_PAGE_FAILURES *= 30*

wrong passwords one page takes from everyone per window before it locks

### heed.review_access.DFLT_UNLOCK_MAX_AGE_S *= 604800*

how long an unlock cookie lasts (never past the page’s expiry)

### *class* heed.review_access.ReviewGate(rootdir, \*, trusted_proxies=(), rate_limiter=None, page_failure_limiter=None, unlock_max_age_s=604800, lock_s=300.0, clock=<built-in function monotonic>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The HTTP side of the gate: refuse, unlock, and limit password tries.

`rate_limiter` counts every try of one client on one page;
`page_failure_limiter` counts the wrong passwords a page takes from everyone and,
past its limit, locks the page’s unlock for `lock_s` seconds. Both are anything
with `allow(key) -> bool` (heed’s Redis limiter fits). Behind a reverse proxy set
`trusted_proxies`.

#### check(request, page_id)

Raise `HTTPException` (404 revoked, 410 expired, 401 locked) unless the
page is open to `request`; an ungated page always is.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### *async* unlock(request, page_id)

Check the posted password; set the unlock cookie when it is right.

* **Return type:**
  `Response`

### heed.review_access.revoke_access(rootdir, page_id)

End page `page_id` for every visitor: it answers 404 from now on.

A page with no access record is first gated (so it can be revoked), then revoked.

### heed.review_access.set_access(rootdir, page_id, `*`, password=None, expires=None)

Gate page `page_id` (creating its access record, or updating it).

`password` (at least 8 characters) and `expires` (`"7d"`, `"2026-11-01"`,
an ISO timestamp, `"never"`) are changed only when given, so
`set_access(root, id, expires="30d")` keeps the password. Returns the record
without the hash. A revoked page stays revoked (`KeyError`).


# _autosummary/heed.routing.html.md

# heed.routing

Where a report goes: server-side site resolution and moderation (holding state).

Two seams, both decided on the server, never by the browser:

- **Site resolution**: a `SinkResolver` maps the *validated* request origin to
  the sink for that site (e.g. which GitHub repo). The widget never names a target, so
  a visitor cannot redirect reports into someone else’s tracker.
  [`sinks_by_origin()`](_autosummary/heed.routing.html.md#heed.routing.sinks_by_origin) builds one from a plain mapping.
- **Moderation**: a `Moderator` looks at a server-enriched report and returns a
  [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict). `hold` parks the report in a holding sink (status `held`)
  > until a human releases it with [`release_held()`](_autosummary/heed.routing.html.md#heed.routing.release_held); `reject` drops it.

  [`accept_all()`](_autosummary/heed.routing.html.md#heed.routing.accept_all) is the default, [`hold_all()`](_autosummary/heed.routing.html.md#heed.routing.hold_all) gives full pre-moderation, and
  [`make_heuristic_moderator()`](_autosummary/heed.routing.html.md#heed.routing.make_heuristic_moderator) holds link floods and blocked terms.

### Module Attributes

| [`CLAIM_PREFIX`](_autosummary/heed.routing.html.md#heed.routing.CLAIM_PREFIX)   | Prefix of the keys reports are claimed under, in the holding store itself, while they are being released (when no separate `claimed_store` is given).   |
|-----------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`accept_all`](_autosummary/heed.routing.html.md#heed.routing.accept_all)(report)                                | The default moderator: everything goes straight to the sink.                 |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`chain_moderators`](_autosummary/heed.routing.html.md#heed.routing.chain_moderators)(\*moderators)                    | Combine moderators; the most severe verdict wins (reject > hold > accept).   |
| [`discard_held`](_autosummary/heed.routing.html.md#heed.routing.discard_held)(report_id, \*, holding_store[, ...]) | Delete a held report for good, with its attachments (e.g. a screenshot).     |
| [`fold_text`](_autosummary/heed.routing.html.md#heed.routing.fold_text)(text)                                   | Normalise text for matching: NFKC, drop format chars (zero-width), casefold. |
| [`hold_all`](_autosummary/heed.routing.html.md#heed.routing.hold_all)(report)                                  | Full pre-moderation: every report waits for a human.                         |
| [`make_heuristic_moderator`](_autosummary/heed.routing.html.md#heed.routing.make_heuristic_moderator)(\*[, max_links, ...])    | Hold reports with more than `max_links` links or any of `blocked_terms`.     |
| [`recover_claimed`](_autosummary/heed.routing.html.md#heed.routing.recover_claimed)(\*, holding_store[, ...])         | Return every claimed report to holding, and the ids returned.                |
| [`release_held`](_autosummary/heed.routing.html.md#heed.routing.release_held)(report_id, \*, holding_store[, ...]) | Release a held report: route it on and remove it from holding.               |
| [`sinks_by_origin`](_autosummary/heed.routing.html.md#heed.routing.sinks_by_origin)(sinks, \*[, default])             | A resolver from an `{origin: sink}` mapping (origins compared normalized).   |

### Classes

| [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)(\*values)   | A moderator's decision about one report.   |
|----------------------------------------------------------------------|--------------------------------------------|

### heed.routing.CLAIM_PREFIX *= 'claimed--'*

Prefix of the keys reports are claimed under, in the holding store itself, while
they are being released (when no separate `claimed_store` is given).

### *class* heed.routing.Verdict(\*values)

Bases: [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Enum`](https://docs.python.org/3/library/enum.html#enum.Enum)

A moderator’s decision about one report.

### heed.routing.accept_all(report)

The default moderator: everything goes straight to the sink.

* **Return type:**
  [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)

### heed.routing.chain_moderators(\*moderators)

Combine moderators; the most severe verdict wins (reject > hold > accept).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)]

### heed.routing.discard_held(report_id, `*`, holding_store, attachment_store=None)

Delete a held report for good, with its attachments (e.g. a screenshot).

The report leaves holding first, so a release that took it meanwhile wins and this
raises `KeyError` before touching its attachments; a crash between the two steps
leaves an orphaned screenshot, never a report pointing at a deleted one. Raises
`KeyError` when `report_id` is not held. A report whose text no longer parses is
still deleted, but its attachments cannot be named and are left. Run it serialised
with [`release_held()`](_autosummary/heed.routing.html.md#heed.routing.release_held) for the same report.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.routing.fold_text(text)

Normalise text for matching: NFKC, drop format chars (zero-width), casefold.

Defeats fullwidth letters and zero-width splitting; it does not map cross-script
look-alikes (e.g. Cyrillic “а”), which needs a confusables table.

```pycon
>>> fold_text("ＣＡＳ​INO")
'casino'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.routing.hold_all(report)

Full pre-moderation: every report waits for a human.

* **Return type:**
  [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)

### heed.routing.make_heuristic_moderator(`*`, max_links=3, blocked_terms=(), on_blocked_term=Verdict.hold)

Hold reports with more than `max_links` links or any of `blocked_terms`.

Cheap, dependency-free spam signals. Holding (not rejecting) is the default so a
false positive costs a human click, not a lost report.

```pycon
>>> mod = make_heuristic_moderator(max_links=1, blocked_terms=["casino"])
>>> from heed.base import Identity
>>> def r(body): return Report(title="t", body=body, identity=Identity(anon_id="a"))
>>> [mod(r(b)).value for b in ["ok", "http://a http://b", "best CASINO"]]
['accept', 'hold', 'hold']
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`Verdict`](_autosummary/heed.routing.html.md#heed.routing.Verdict)]

### heed.routing.recover_claimed(\*, holding_store, claimed_store=None, stale_after=None, clock=<built-in function time>)

Return every claimed report to holding, and the ids returned.

A claim outlives its [`release_held()`](_autosummary/heed.routing.html.md#heed.routing.release_held) only if the process died mid-release
(the sink may or may not have accepted the report, so a recovered report may be
sent twice – never zero times). Pass the same `claimed_store` as to
[`release_held()`](_autosummary/heed.routing.html.md#heed.routing.release_held).

An in-flight release’s claim looks the same as a stranded one. With one process,
call this when no release is running (e.g. at startup) and leave `stale_after`
unset: every claim is recovered. With several workers, one worker’s startup can
overlap another’s release, so pass `stale_after` (seconds; longer than any sink
call can take plus the clock skew between workers, e.g. `600`): only claims older
than that are recovered (and claims stamped further ahead than that, by a clock
running fast). Claims made before claim keys carried a time count as stale. A
release whose claim is recovered anyway puts the report back in holding and fails.
Beside a dedicated claims store, `claimed--` claims an older heed left in holding
are recovered too (which lists holding once).

Only a valid report (whose own id matches its claim key) is ever written to
holding, and a valid holding copy is never replaced: a claim whose report is
intact in holding is just dropped (even a torn one), and one whose holding copy
is torn or missing restores it. Otherwise a claim that is not a valid report is
left in place, and not returned.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### heed.routing.release_held(report_id, \*, holding_store, sink=None, resolve_sink=None, claimed_store=None, claim_move=None, clock=<built-in function time>)

Release a held report: route it on and remove it from holding.

`holding_store` is the store behind the holding sink (a `StoreSink`’s
`.store`). The destination is `sink`, or — for a multi-site backend — the sink
`resolve_sink` gives for the report’s own origin (pass exactly one).

The report is claimed before submitting, so a second release while the first is in
flight finds nothing to send. Claiming *moves* it: it is written under a claim key
of its own (`<id>--<time>-<token>`) in the claims store and only then deleted
from holding. The claims store is `claimed_store` if given, else the one a
`make_holding_store` store carries, else (legacy) `holding_store` itself under a
`claimed--` prefix – which makes every release list the whole holding store.
If the sink fails the report is put back in holding (by the same atomic move it was
claimed with, when there is one, so no release ever reads a half-written report);
a release only ever deletes its own claim, and only once the sink has accepted the
report or it is back in holding. So a crash at any point leaves the report in
holding, in the claims, or in both – never lost – and [`recover_claimed()`](_autosummary/heed.routing.html.md#heed.routing.recover_claimed)
returns stranded claims to holding. A report with a claim is not released again
until then.

Two releases of the same report at the same moment send it once when the claim is
an atomic move (`claim_move`, a [`heed.storage.ClaimMove`](_autosummary/heed.storage.html.md#heed.storage.ClaimMove)): only one of them
gets the report, the other raises `KeyError`. A `make_holding_store` store
carries one (`os.rename` on disk, `dict.pop` in memory) and it is used when
`claim_move` is not given and the claims store is that store’s own (not through
a `dol` wrapper of it, whose keys differ). Otherwise
claiming is a copy and a delete on a plain mapping, and one interleaving leaves a
claim on a report the other release already sent, so the next
[`recover_claimed()`](_autosummary/heed.routing.html.md#heed.routing.recover_claimed) sends it again (issue #24): serialise releases of one
report, or pass `claim_move` (e.g. a Redis `RENAMENX`).

* **Return type:**
  [`SinkResult`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.SinkResult)

### heed.routing.sinks_by_origin(sinks, `*`, default=None)

A resolver from an `{origin: sink}` mapping (origins compared normalized).

Unknown origins resolve to `default`; with no default they resolve to None, and
the router refuses them.

```pycon
>>> from heed.sinks import StoreSink
>>> a = StoreSink({})
>>> resolve = sinks_by_origin({"https://a.example": a})
>>> resolve("HTTPS://A.example/") is a, resolve("https://b.example")
(True, None)
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]]


# _autosummary/heed.scores.html.md

# heed.scores

Feedback as score lines, for a monitoring loop to count.

A monitoring loop (measure, analyse, plan, execute) reads numbers with their `n`,
not issue bodies. [`score_lines()`](_autosummary/heed.scores.html.md#heed.scores.score_lines) turns stored reports into one flat JSON-ready
line each, in the shape of a human score on a trace (OpenInference’s annotation:
`name`, `label`, `annotator_kind`; plus `value` and `source`, the shape a
measure-and-improve loop counts), and the keys a loop joins and groups on (system,
version, session, tool). Free text never goes into a line: the report id points back
to it.

Which reports came from a conversation, and their kind, is read from what only the
server sets (the report’s `origin` and labels), never from `env.extra`, which a
widget client fills freely; the context fields are read only from those reports.

The caller and the session are pseudonymised with a keyed hash (HMAC-SHA256 under a
secret `salt`, required: give it, or set `HEED_SCORES_SALT`), so a loop can count
distinct people without holding who they are. That is pseudonymous, not anonymous,
data: whoever holds the key and a list of names can re-identify people, so keep the key
apart from the lines.

```pycon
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
```

From the command line, over a report directory:

```default
HEED_SCORES_SALT=... heed-feedback scores ~/.local/share/heed/feedback/my-connector
```

### Module Attributes

| [`KIND_VALUES`](_autosummary/heed.scores.html.md#heed.scores.KIND_VALUES)   | kind -> value; kept equal to `heed.connector.KINDS` (checked by a test).   |
|----------------------------------------------------------------|----------------------------------------------------------------------------|

### Functions

| [`caller_key`](_autosummary/heed.scores.html.md#heed.scores.caller_key)(caller, \*, salt)                     | A short keyed hash of the caller (`""` for none): countable, not readable.                                                                  |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| [`from_assistant`](_autosummary/heed.scores.html.md#heed.scores.from_assistant)(report)                           | Whether [`heed.connector`](_autosummary/heed.connector.html.md#module-heed.connector) filed `report` (read from server-set fields). |
| [`main`](_autosummary/heed.scores.html.md#heed.scores.main)([argv])                                     | `heed-feedback scores DIR [--salt-file F] [--all]`: score lines as JSON lines.                                                              |
| [`resolve_salt`](_autosummary/heed.scores.html.md#heed.scores.resolve_salt)([salt])                             | The key for the hashes: `salt`, else `$HEED_SCORES_SALT`; never empty.                                                                      |
| [`score_line`](_autosummary/heed.scores.html.md#heed.scores.score_line)(report, \*, salt)                     | One score line for `report` (see the module).                                                                                               |
| [`score_lines`](_autosummary/heed.scores.html.md#heed.scores.score_lines)(reports, \*[, salt, assistant_only]) | Score lines for `reports`, oldest first.                                                                                                    |
| [`stored_reports`](_autosummary/heed.scores.html.md#heed.scores.stored_reports)(store)                            | The reports in a report store (keys that do not parse are skipped).                                                                         |

### heed.scores.KIND_VALUES *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [int](https://docs.python.org/3/builtins/functions.html#int)]* *= {'correction': -1, 'idea': 0, 'praise': 1, 'problem': -1, 'question': 0}*

kind -> value; kept equal to `heed.connector.KINDS` (checked by a test).

### heed.scores.caller_key(caller, `*`, salt)

A short keyed hash of the caller (`""` for none): countable, not readable.

```pycon
>>> caller_key("ana@x.org", salt="s") == caller_key("ANA@x.org", salt="s")
True
>>> caller_key(None, salt="s")
''
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.scores.from_assistant(report)

Whether [`heed.connector`](_autosummary/heed.connector.html.md#module-heed.connector) filed `report` (read from server-set fields).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.scores.main(argv=None)

`heed-feedback scores DIR [--salt-file F] [--all]`: score lines as JSON lines.

The key comes from `$HEED_SCORES_SALT` or a file, never the command line (it
would land in shell history and the process list).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.scores.resolve_salt(salt=None)

The key for the hashes: `salt`, else `$HEED_SCORES_SALT`; never empty.

```pycon
>>> resolve_salt("k")
'k'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.scores.score_line(report, `*`, salt)

One score line for `report` (see the module).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### heed.scores.score_lines(reports, `*`, salt=None, assistant_only=True)

Score lines for `reports`, oldest first.

`assistant_only` keeps the reports filed from a conversation
([`heed.connector`](_autosummary/heed.connector.html.md#module-heed.connector)); turn it off to score widget reports too (their `value`
is `None`: a widget report carries no polarity). `salt`: see
[`resolve_salt()`](_autosummary/heed.scores.html.md#heed.scores.resolve_salt).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### heed.scores.stored_reports(store)

The reports in a report store (keys that do not parse are skipped).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)]


# _autosummary/heed.security.html.md

# heed.security

Public-endpoint hardening (the ingest endpoint is unauthenticated and hostile).

Everything here is a small function or a strategy behind a protocol, so the router
composes them and deployments swap implementations without touching it:

- **Origins / CORS**: [`origin_allowed()`](_autosummary/heed.security.html.md#heed.security.origin_allowed), [`cors_headers()`](_autosummary/heed.security.html.md#heed.security.cors_headers),
  [`preflight_headers()`](_autosummary/heed.security.html.md#heed.security.preflight_headers).
- **Client identity for rate limiting**: [`client_ip()`](_autosummary/heed.security.html.md#heed.security.client_ip) (honours
  `X-Forwarded-For` only from trusted proxies), and [`request_client_ip()`](_autosummary/heed.security.html.md#heed.security.request_client_ip), the
  one place that reads it from a request.
- **Rate limiting**: the [`RateLimiter`](_autosummary/heed.security.html.md#heed.security.RateLimiter) protocol, an in-memory default
  ([`InMemoryRateLimiter`](_autosummary/heed.security.html.md#heed.security.InMemoryRateLimiter), per process) and [`RedisRateLimiter`](_autosummary/heed.security.html.md#heed.security.RedisRateLimiter) (shared
  across workers), looked up by name via [`make_rate_limiter()`](_autosummary/heed.security.html.md#heed.security.make_rate_limiter).
- **Bot gate**: the [`BotVerifier`](_autosummary/heed.security.html.md#heed.security.BotVerifier) protocol and [`SiteverifyBotVerifier`](_autosummary/heed.security.html.md#heed.security.SiteverifyBotVerifier)
  for Cloudflare Turnstile / hCaptcha, built by [`make_bot_verifier()`](_autosummary/heed.security.html.md#heed.security.make_bot_verifier) only when a
  secret is configured (off otherwise).
- **Attachments**: [`sniff_image_type()`](_autosummary/heed.security.html.md#heed.security.sniff_image_type) checks screenshot magic bytes (and
  `images.py` rewrites them); [`attachment_headers()`](_autosummary/heed.security.html.md#heed.security.attachment_headers) is how to serve them.

### Module Attributes

| [`ATTACHMENT_RESPONSE_HEADERS`](_autosummary/heed.security.html.md#heed.security.ATTACHMENT_RESPONSE_HEADERS)   | Response headers for serving a stored attachment, whatever its bytes contain: never sniffed as another type, never allowed to run script or load anything, never cached by shared caches.   |
|--------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`attachment_headers`](_autosummary/heed.security.html.md#heed.security.attachment_headers)(media_type, \*[, ...])         | Headers for serving a stored screenshot (issue #15).                                                                     |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| [`client_ip`](_autosummary/heed.security.html.md#heed.security.client_ip)(peer, forwarded_for, \*[, ...])         | The client address to rate-limit on (`enlace.ratelimit.client_address()`).                                               |
| [`cors_headers`](_autosummary/heed.security.html.md#heed.security.cors_headers)(origin, allowed, \*[, ...])          | CORS response headers for `origin`, or `{}` when it is not allowed.                                                      |
| [`make_bot_verifier`](_autosummary/heed.security.html.md#heed.security.make_bot_verifier)(provider, secret, \*\*kwargs)   | Return a verifier, or `None` (gate off) when no secret is configured.                                                    |
| [`make_rate_limiter`](_autosummary/heed.security.html.md#heed.security.make_rate_limiter)([backend, window_seconds, ...]) | Build a limiter from the `rate_limiter_backends` registry by name.                                                       |
| [`normalize_origin`](_autosummary/heed.security.html.md#heed.security.normalize_origin)(origin)                          | Canonical form of an origin for comparison (lower-case, no trailing slash).                                              |
| [`origin_allowed`](_autosummary/heed.security.html.md#heed.security.origin_allowed)(origin, allowed)                   | True if origin is permitted; `allowed=None` allows any (the dev default).                                                |
| [`preflight_headers`](_autosummary/heed.security.html.md#heed.security.preflight_headers)(origin, allowed, \*[, ...])     | Headers answering a CORS preflight, or `{}` when the origin is not allowed.                                              |
| [`rate_limit_key`](_autosummary/heed.security.html.md#heed.security.rate_limit_key)(ip, \*[, ipv6_prefix])             | The bucket key for `ip`: IPv4 as-is, IPv6 grouped by its /`ipv6_prefix`.                                                 |
| [`request_client_ip`](_autosummary/heed.security.html.md#heed.security.request_client_ip)(request, \*[, trusted_proxies]) | The client address of `request`: [`client_ip()`](_autosummary/heed.security.html.md#heed.security.client_ip) over its peer and headers. |
| [`sniff_image_type`](_autosummary/heed.security.html.md#heed.security.sniff_image_type)(data)                            | The media type of `data` from its magic bytes, or None if not an allowed image.                                          |

### Classes

| [`BotVerifier`](_autosummary/heed.security.html.md#heed.security.BotVerifier)(\*args, \*\*kwargs)                | Verify a human-challenge token server-side; True means "looks human".        |
|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`InMemoryRateLimiter`](_autosummary/heed.security.html.md#heed.security.InMemoryRateLimiter)(\*[, max_per_window, ...]) | Sliding-window, in-memory limiter.                                           |
| [`RateLimiter`](_autosummary/heed.security.html.md#heed.security.RateLimiter)(\*args, \*\*kwargs)                | Decide whether a request keyed by `key` (e.g. client IP) is allowed now.     |
| [`RedisRateLimiter`](_autosummary/heed.security.html.md#heed.security.RedisRateLimiter)(client, \*[, ...])            | Fixed-window limiter in Redis — one count shared by every worker and host.   |
| [`SiteverifyBotVerifier`](_autosummary/heed.security.html.md#heed.security.SiteverifyBotVerifier)(secret, \*[, ...])       | Turnstile / hCaptcha verification (both speak the same siteverify protocol). |

### heed.security.ATTACHMENT_RESPONSE_HEADERS *= {'Cache-Control': 'private, no-store', 'Content-Security-Policy': "default-src 'none'; sandbox", 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'}*

Response headers for serving a stored attachment, whatever its bytes contain:
never sniffed as another type, never allowed to run script or load anything, never
cached by shared caches.

### *class* heed.security.BotVerifier(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Verify a human-challenge token server-side; True means “looks human”.

### *class* heed.security.InMemoryRateLimiter(\*, max_per_window=30, window_seconds=60.0, max_keys=100000, clock=<built-in function monotonic>)

Bases: `_WindowKnobs`, `SlidingWindowLimiter`

Sliding-window, in-memory limiter. Per process — NOT shared across workers.

Fine for a single-worker deployment; with several workers each one counts alone,
so the effective limit is multiplied. Use [`RedisRateLimiter`](_autosummary/heed.security.html.md#heed.security.RedisRateLimiter) there. The
number of tracked keys is bounded (`max_keys`, least-recently-seen evicted) so a
flood of distinct keys cannot exhaust memory.

### *class* heed.security.RateLimiter(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Decide whether a request keyed by `key` (e.g. client IP) is allowed now.

### *class* heed.security.RedisRateLimiter(client, \*, max_per_window=30, window_seconds=60.0, namespace='heed:rl', fallback=None, max_keys=100000, clock=<built-in function time>)

Bases: `_WindowKnobs`, `RedisLimiter`

Fixed-window limiter in Redis — one count shared by every worker and host.

`client` is any redis-py compatible client (injected; tests use a fake). When
Redis errors, the request is decided by `fallback` (a per-process in-memory
limiter by default), so an outage degrades protection instead of either dropping
all feedback or removing the limit. `from_url()` builds the client from a
`redis://` URL (needs the `[redis]` extra).

After a Redis error the fallback alone decides for `retry_seconds` (5 s by
default) before Redis is tried again, so a hung Redis costs one socket timeout
per interval, not one per request; one warning per outage is logged, on the
`enlace.ratelimit` logger. An `allow`-only `fallback` is wrapped to answer
`acquire` too, so `.fallback` is then that wrapper (its `.limiter` is
yours). Counters are named `{namespace}:{window}:{key}:{window number}`.

#### install_hint *= 'pip install "heed-feedback[redis] @ git+https://github.com/i2mint/heed"'*

Shown when the optional `redis` client is not installed.

### *class* heed.security.SiteverifyBotVerifier(secret, \*, verify_url='https://challenges.cloudflare.com/turnstile/v0/siteverify', expected_hostnames=None, timeout=5.0, max_token_chars=4096, http_post=<function \_urllib_post_form>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Turnstile / hCaptcha verification (both speak the same siteverify protocol).

Fails closed: a missing token, a network error, or a malformed answer all verify
as False. `expected_hostnames`, when given, also rejects tokens solved on
another site. `http_post` is injectable (tests never touch the network).

### heed.security.attachment_headers(media_type, `*`, filename=None, cross_origin=False)

Headers for serving a stored screenshot (issue #15). Use them on every response
that returns attachment bytes, ideally from an origin separate from the app’s.

Only the image types heed accepts are served as themselves; anything else is sent as
an opaque download. Embedding is limited to the same site
(`Cross-Origin-Resource-Policy: same-site`) unless `cross_origin=True`, which a
screenshot embedded elsewhere (e.g. in a GitHub issue) needs.

```pycon
>>> h = attachment_headers("image/png", filename="r1.png")
>>> h["Content-Type"], h["X-Content-Type-Options"], h["Content-Disposition"]
('image/png', 'nosniff', 'inline; filename="r1.png"')
>>> attachment_headers("text/html")["Content-Type"]
'application/octet-stream'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### heed.security.client_ip(peer, forwarded_for, `*`, trusted_proxies=())

The client address to rate-limit on (`enlace.ratelimit.client_address()`).

`X-Forwarded-For` is attacker-controlled unless the direct peer is a trusted
proxy, so it is only consulted then — and read right-to-left, skipping trusted
hops, so a client cannot prepend a fake address. A hop that is not an address
stops the walk (the peer is used).

```pycon
>>> client_ip("10.0.0.1", "6.6.6.6, 1.2.3.4", trusted_proxies=["10.0.0.0/8"])
'1.2.3.4'
>>> client_ip("5.5.5.5", "1.2.3.4")  # untrusted peer: header ignored
'5.5.5.5'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.security.cors_headers(origin, allowed, `*`, allow_credentials=False)

CORS response headers for `origin`, or `{}` when it is not allowed.

The request’s own origin is echoed (never `*`) so the response is correct with
or without credentials; `Vary: Origin` keeps shared caches honest.
`Retry-After` is exposed so the widget can tell a visitor when to retry.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### heed.security.make_bot_verifier(provider, secret, \*\*kwargs)

Return a verifier, or `None` (gate off) when no secret is configured.

`provider` defaults to `"turnstile"` when a secret is given.

* **Return type:**
  [`BotVerifier`](_autosummary/heed.security.html.md#heed.security.BotVerifier) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.security.make_rate_limiter(backend='memory', `*`, max_per_window, window_seconds=60.0, namespace='ip', redis_url=None, max_keys=100000, redis_socket_timeout=0.5)

Build a limiter from the `rate_limiter_backends` registry by name.

* **Return type:**
  [`RateLimiter`](_autosummary/heed.security.html.md#heed.security.RateLimiter)

### heed.security.normalize_origin(origin)

Canonical form of an origin for comparison (lower-case, no trailing slash).

```pycon
>>> normalize_origin("HTTPS://App.Example/")
'https://app.example'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.security.origin_allowed(origin, allowed)

True if origin is permitted; `allowed=None` allows any (the dev default).

```pycon
>>> origin_allowed("https://a.example", ["https://a.example"])
True
>>> origin_allowed(None, ["https://a.example"])
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.security.preflight_headers(origin, allowed, `*`, allow_credentials=False, max_age_seconds=600, methods='POST, OPTIONS', request_headers=None)

Headers answering a CORS preflight, or `{}` when the origin is not allowed.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### heed.security.rate_limit_key(ip, `*`, ipv6_prefix=64)

The bucket key for `ip`: IPv4 as-is, IPv6 grouped by its /`ipv6_prefix`.

One IPv6 host typically owns a whole /64, so per-address buckets are trivially
dodged by rotating addresses (`enlace.ratelimit.bucket_key()`).

```pycon
>>> rate_limit_key("2001:db8::1") == rate_limit_key("2001:db8::ffff")
True
>>> rate_limit_key("1.2.3.4")
'1.2.3.4'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.security.request_client_ip(request, `*`, trusted_proxies=())

The client address of `request`: [`client_ip()`](_autosummary/heed.security.html.md#heed.security.client_ip) over its peer and headers.

Every `X-Forwarded-For` line counts, joined in the order received: a proxy may
append its own line rather than extend the one it was given.

```pycon
>>> from starlette.requests import Request
>>> lines = [(b"x-forwarded-for", b"6.6.6.6"), (b"x-forwarded-for", b"1.2.3.4")]
>>> scope = {"type": "http", "client": ("10.0.0.1", 5000), "headers": lines}
>>> request_client_ip(Request(scope), trusted_proxies=["10.0.0.0/8"])
'1.2.3.4'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.security.sniff_image_type(data)

The media type of `data` from its magic bytes, or None if not an allowed image.

Never trust the client’s declared content type: an “image” might be HTML/SVG.

```pycon
>>> sniff_image_type(b"\x89PNG\r\n\x1a\n...")
'image/png'
>>> sniff_image_type(b"<svg onload=alert(1)>") is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/heed.serving.html.md

# heed.serving

Serve stored screenshots: a read-only route meant for its own origin (issue #19).

heed stores sanitized screenshots in the attachment store (`images.py`); a GitHub
issue can only show one through a URL (design.md §9). This module is that URL’s server:

- `AttachmentSigner` mints and checks signed URLs. Report ids are not secrets (the
  submit response, the report JSON, logs and holding stores all carry them), so by
  default a screenshot is served only with a valid HMAC signature, which only the
  backend can make — typically when a sink embeds the screenshot in an issue. Held or
  rejected reports’ screenshots therefore have no URL at all.
- `make_attachment_router` / `make_attachment_app` serve `GET <path>/<ref>` with
  `attachment_headers` on every response. Mount them on a dedicated origin (a
  subdomain such as `files.example.com`), never the app’s: `allowed_hosts` refuses
  any other `Host`.
- `screenshot_url_resolver` plugs the signer into
  `GitHubIssuesSink(screenshot_url=)`.

```pycon
>>> from fastapi.testclient import TestClient
>>> from heed.images import _tiny_png
>>> store = {"0123456789abcdef0123456789abcdef.png": _tiny_png()}
>>> signer = AttachmentSigner("k" * 32)
>>> app = make_attachment_app(store, signer=signer, allowed_hosts=["testserver"])
>>> url = signer.url("/attachments", "0123456789abcdef0123456789abcdef.png")
>>> r = TestClient(app).get(url)
>>> r.status_code, r.headers["content-type"], r.headers["x-content-type-options"]
(200, 'image/png', 'nosniff')
>>> TestClient(app).get("/attachments/0123456789abcdef0123456789abcdef.png").status_code
404
```

### Module Attributes

| [`DEFAULT_REF_PATTERN`](_autosummary/heed.serving.html.md#heed.serving.DEFAULT_REF_PATTERN)   | `{uuid4 hex}.{image extension}` (`process_submission`).   |
|------------------------------------------------------------------------|-----------------------------------------------------------|
| [`ANY_HOST`](_autosummary/heed.serving.html.md#heed.serving.ANY_HOST)              | the route answers on every host.                          |

### Functions

| [`make_attachment_app`](_autosummary/heed.serving.html.md#heed.serving.make_attachment_app)(attachment_store, ...)    | A standalone app serving only the attachment route (no docs, no OpenAPI): run it on the dedicated attachment origin.                |
|------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| [`make_attachment_router`](_autosummary/heed.serving.html.md#heed.serving.make_attachment_router)(attachment_store, \*)  | A router serving `GET {path}/{ref}` from `attachment_store`, read-only.                                                             |
| [`screenshot_url_resolver`](_autosummary/heed.serving.html.md#heed.serving.screenshot_url_resolver)(base_url, signer, \*) | A `GitHubIssuesSink(screenshot_url=...)` callable: the report's first image attachment as a (signed) URL under `base_url`, or None. |

### Classes

| [`AttachmentSigner`](_autosummary/heed.serving.html.md#heed.serving.AttachmentSigner)(key, \*[, previous_keys, ...])   | Mint and check signed attachment URLs (HMAC-SHA256 over the ref and expiry).   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### heed.serving.ANY_HOST *= '\*'*

the route answers on every host.

* **Type:**
  `allowed_hosts=ANY_HOST` (or `["*"]`)

### *class* heed.serving.AttachmentSigner(key, \*, previous_keys=(), ttl_seconds=None, clock=<built-in function time>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Mint and check signed attachment URLs (HMAC-SHA256 over the ref and expiry).

`ttl_seconds=None` (the default) signs URLs that never expire: a GitHub issue
keeps showing its screenshot, and access is revoked by deleting the attachment or
rotating the key. A ttl makes URLs expire, which suits links handed to people rather
than embedded in issues. `previous_keys` still verify (never sign), for rotation.

```pycon
>>> s = AttachmentSigner("k" * 32, ttl_seconds=60, clock=lambda: 1000)
>>> q = s.sign("ab.png")
>>> q["exp"], s.verify("ab.png", **q), s.verify("other.png", **q)
('1060', True, False)
>>> later = AttachmentSigner("k" * 32, ttl_seconds=60, clock=lambda: 2000)
>>> later.verify("ab.png", **q)
False
```

#### *classmethod* from_config(config, \*\*kwargs)

The signer `config` describes, or None if it has no signing key.

* **Return type:**
  [`AttachmentSigner`](_autosummary/heed.serving.html.md#heed.serving.AttachmentSigner) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### sign(ref)

The query parameters authorising `ref`: `sig`, and `exp` with a ttl.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### url(base_url, ref)

`{base_url}/{ref}?...`: the signed URL of `ref` under `base_url`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### verify(ref, `*`, sig=None, exp=None)

Whether `sig` (and `exp`, if any) authorise `ref` right now.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.serving.DEFAULT_REF_PATTERN *= re.compile('[0-9a-f]{32}\\\\.(?:png|jpg|webp)')*

`{uuid4 hex}.{image extension}` (`process_submission`).
Anything else is refused before the store is touched (no path tricks into a file
store).

* **Type:**
  Refs heed itself writes

### heed.serving.make_attachment_app(attachment_store, \*\*router_kwargs)

A standalone app serving only the attachment route (no docs, no OpenAPI): run it
on the dedicated attachment origin. Keyword arguments go to
`make_attachment_router`.

* **Return type:**
  `FastAPI`

### heed.serving.make_attachment_router(attachment_store, `*`, config=None, signer=None, allow_unsigned=False, allowed_hosts=None, cross_origin=False, cache_control=None, max_bytes=None, path='/attachments', ref_pattern=re.compile('[0-9a-f]{32}\\\\.(?:png|jpg|webp)'))

A router serving `GET {path}/{ref}` from `attachment_store`, read-only.

Every response that returns bytes carries `attachment_headers`; the bytes are
re-sniffed, and anything that is not the image its extension names is sent as an
opaque download. A missing, malformed, unsigned or expired ref is the same bare 404,
so the route is no oracle for which reports exist; a wrong `Host` is a 421 (a
deployment error worth seeing). Behind a reverse proxy, the `Host` checked is the
one the proxy forwards: keep it the browser’s (Caddy and nginx can).

* **Parameters:**
  * **attachment_store** ([`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)]) – Where `process_submission` put the screenshots.
  * **config** ([`HeedConfig`](_autosummary/heed.config.html.md#heed.config.HeedConfig) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Defaults for `signer` (`attachment_signing_key`,
    `attachment_url_ttl_seconds`) and `allowed_hosts`
    (`attachment_hosts`).
  * **signer** ([`AttachmentSigner`](_autosummary/heed.serving.html.md#heed.serving.AttachmentSigner) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Required unless `allow_unsigned`: report ids are not secret.
  * **allow_unsigned** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Serve any ref without a signature (a ref is then the
    capability). Only for stores whose every screenshot may be public.
  * **allowed_hosts** ([`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Hostnames this route answers on: the dedicated attachment origin.
    Required (here or as `config.attachment_hosts`): `ANY_HOST` says any
    host is fine, which is only right when the route has no origin of its own.
  * **cross_origin** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – `Cross-Origin-Resource-Policy: cross-origin`, which an image
    embedded in a GitHub issue needs (GitHub’s camo proxy fetches it).
  * **cache_control** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Replaces the `Cache-Control` of a served image (default
    `private, no-store`), e.g. `public, max-age=300` if GitHub’s camo proxy
    should cache signed, cross-origin images. Defaults to
    `config.attachment_cache_control`.
  * **max_bytes** ([`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)) – Stored values larger than this are not served (a bare 404 and a
    warning). Defaults to `config.max_screenshot_bytes`. It does not stop a
    store from reading the value into memory; it keeps serving from relying on
    the ingest cap alone.
  * **ref_pattern** ([`Pattern`](https://docs.python.org/3/library/re.html#re.Pattern)) – Refs to serve (full match); the default is what heed writes.
* **Return type:**
  `APIRouter`

### heed.serving.screenshot_url_resolver(base_url, signer, `*`, ref_pattern=re.compile('[0-9a-f]{32}\\\\.(?:png|jpg|webp)'))

A `GitHubIssuesSink(screenshot_url=...)` callable: the report’s first image
attachment as a (signed) URL under `base_url`, or None.

Pass `signer=None` only if the attachment route was built with `allow_unsigned`.
Refs the route would not serve (`ref_pattern`) get no URL.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Report`](_autosummary/heed.base.html.md#heed.base.Report)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]


# _autosummary/heed.sinks.html.md

# heed.sinks

Sinks: pluggable report destinations (strategy pattern).

Import the sink you need, or look one up by short name via [`get_sink_class()`](_autosummary/heed.sinks.html.md#heed.sinks.get_sink_class).

### Functions

| [`github_sink_from_token`](_autosummary/heed.sinks.html.md#heed.sinks.github_sink_from_token)(repo, token, \*\*kwargs)   | Build a GitHubIssuesSink that creates issues in `repo` ('owner/name').   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`render_issue_body`](_autosummary/heed.sinks.html.md#heed.sinks.render_issue_body)(report, \*[, ...])              | Render a report as a GitHub-flavoured markdown issue body.               |
| [`get_sink_class`](_autosummary/heed.sinks.html.md#heed.sinks.get_sink_class)(name)                              | Return a registered sink class by short name (e.g. 'github', 'store').   |

### Classes

| [`Sink`](_autosummary/heed.sinks.html.md#heed.sinks.Sink)(\*args, \*\*kwargs)                          | Anything that can receive a report.                                       |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`BaseSink`](_autosummary/heed.sinks.html.md#heed.sinks.BaseSink)()                                        | Convenience base giving no-op defaults for the optional sink methods.     |
| [`SinkResult`](_autosummary/heed.sinks.html.md#heed.sinks.SinkResult)(\*, ok[, external_ref, url, ...])      | Outcome of routing a report to a sink.                                    |
| [`DupCandidate`](_autosummary/heed.sinks.html.md#heed.sinks.DupCandidate)(\*, external_ref[, score, title])    | A possible duplicate of an incoming report.                               |
| [`StoreSink`](_autosummary/heed.sinks.html.md#heed.sinks.StoreSink)(store)                                  | Persist each report as JSON into a dol-style store keyed by report id.    |
| [`GitHubIssuesSink`](_autosummary/heed.sinks.html.md#heed.sinks.GitHubIssuesSink)(create_issue, \*[, ...])         | Route a report to a GitHub issue via an injected `create_issue` callable. |
| [`CategorySink`](_autosummary/heed.sinks.html.md#heed.sinks.CategorySink)(sinks, \*, default)                  | Route by `report.category`; unlisted categories go to `default`.          |
| [`CategoryTreatment`](_autosummary/heed.sinks.html.md#heed.sinks.CategoryTreatment)([labels, title_prefix, detail]) | What one category of report becomes as a GitHub issue.                    |

### *class* heed.sinks.BaseSink

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Convenience base giving no-op defaults for the optional sink methods.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### public_items(`*`, category=None)

The items a public board may show (default: none; see [`heed.board`](_autosummary/heed.board.html.md#module-heed.board)).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### *class* heed.sinks.CategorySink(sinks, `*`, default)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route by `report.category`; unlisted categories go to `default`.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### is_composite_sink *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[[bool](https://docs.python.org/3/builtins/functions.html#bool)]* *= True*

Marks a sink that holds other sinks, so code walking a sink tree (the
held-report release guard) does not mistake any sink with a `sinks` method.

#### public_items(`*`, category=None)

Every distinct member sink’s public items (a shared link once).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### sink_for(category)

The sink that receives reports of `category`.

* **Return type:**
  [`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)

#### sinks()

Every distinct member sink, including the default.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]

### *class* heed.sinks.CategoryTreatment(labels=None, title_prefix='', detail=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one category of report becomes as a GitHub issue.

`detail="light"` is the feature-request intake: the idea and who asked, without
the browser/console/network dump or a screenshot, which say nothing about a wish.

### *class* heed.sinks.DupCandidate(`*`, external_ref, score=0.0, title=None)

Bases: `BaseModel`

A possible duplicate of an incoming report.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.sinks.GitHubIssuesSink(create_issue, \*, label_map=None, screenshot_url=None, treatments=None, list_issues=None, public_label='public', status_labels=None, allowed_report_labels=(), max_creates_per_minute=60, max_creates_per_hour=400, clock=<built-in function monotonic>, throttle=None)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route a report to a GitHub issue via an injected `create_issue` callable.

`treatments` says, per category, the labels, a title prefix and how much context
the issue carries (`label_map` is the older labels-only spelling and still wins
for labels). With `list_issues` it can also read its issues back as a board’s
[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem) entries: only those carrying `public_label`, with
status from `status_labels` (or the issue’s closed state) and votes from the 👍
reactions.

#### public_items(`*`, category=None)

The board’s items: issues labelled `public_label`, as `PublicItem`.

Empty without `list_issues`. Only title, category, status, link, votes and
dates leave the sink: never an issue body (which holds the reporter’s
environment and identity).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### treatment(category)

The treatment applied to reports of `category`.

* **Return type:**
  [`CategoryTreatment`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.CategoryTreatment)

### *class* heed.sinks.Sink(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Anything that can receive a report. `submit` is the only required method.

### *class* heed.sinks.SinkResult(`*`, ok, external_ref=None, url=None, detail=None, retry_after=None)

Bases: `BaseModel`

Outcome of routing a report to a sink.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### retry_after *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Set with `ok=False` when the sink took nothing *because it is over a limit it
keeps for its destination*: the seconds after which the same report may be
sent again. The ingest endpoint answers it as a retryable 503, not as a
lost report.

### *class* heed.sinks.StoreSink(store)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Persist each report as JSON into a dol-style store keyed by report id.

The zero-configuration default when no external sink (e.g. GitHub) is configured.
`store` is any `MutableMapping[str, str]` (a plain dict, a `dol` file store,
S3, …) — dependency-injected so the sink stays testable.

#### find_duplicates(report)

Cheap title-equality duplicate scan over stored reports.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

### heed.sinks.get_sink_class(name)

Return a registered sink class by short name (e.g. ‘github’, ‘store’).

* **Return type:**
  [`type`](https://docs.python.org/3/builtins/functions.html#type)

### heed.sinks.github_sink_from_token(repo, token, \*\*kwargs)

Build a GitHubIssuesSink that creates issues in `repo` (‘owner/name’).

Requires the `github` extra. `token` is a server-side credential (a GitHub
App installation token or a PAT) — never shipped to the browser.

* **Return type:**
  [`GitHubIssuesSink`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.GitHubIssuesSink)

### heed.sinks.render_issue_body(report, `*`, screenshot_url=None, light=False)

Render a report as a GitHub-flavoured markdown issue body.

`light` leaves out the environment, console and network (a feature request’s
intake; a screenshot the server kept is still linked): the idea, the page it came
from, and who asked.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### Modules

| [`base`](_autosummary/heed.sinks.base.html.md#module-heed.sinks.base)         | The sink abstraction — where a report goes (strategy pattern).                   |
|--------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|
| [`category`](_autosummary/heed.sinks.category.html.md#module-heed.sinks.category) | A sink that sends each category of report to its own sink.                       |
| [`github`](_autosummary/heed.sinks.github.html.md#module-heed.sinks.github)     | A sink that turns a report into a GitHub issue.                                  |
| [`store`](_autosummary/heed.sinks.store.html.md#module-heed.sinks.store)       | A sink that persists reports into a Mapping (the default, dependency-free sink). |


# _autosummary/heed.sinks.base.html.md

# heed.sinks.base

The sink abstraction — where a report goes (strategy pattern).

A sink is the only thing that decides what becomes of a report. The ingest layer calls
`Sink.submit()`; richer sinks may also offer duplicate detection and
acknowledgement, and may list its public items for a board ([`heed.board`](_autosummary/heed.board.html.md#module-heed.board)). New
destinations are added by writing a sink, never by editing a dispatcher.

### Classes

| [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)()                                     | Convenience base giving no-op defaults for the optional sink methods.   |
|-------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)(\*, external_ref[, score, title]) | A possible duplicate of an incoming report.                             |
| [`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)(\*args, \*\*kwargs)                       | Anything that can receive a report.                                     |
| [`SinkResult`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.SinkResult)(\*, ok[, external_ref, url, ...])   | Outcome of routing a report to a sink.                                  |

### *class* heed.sinks.base.BaseSink

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Convenience base giving no-op defaults for the optional sink methods.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### public_items(`*`, category=None)

The items a public board may show (default: none; see [`heed.board`](_autosummary/heed.board.html.md#module-heed.board)).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

### *class* heed.sinks.base.DupCandidate(`*`, external_ref, score=0.0, title=None)

Bases: `BaseModel`

A possible duplicate of an incoming report.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### *class* heed.sinks.base.Sink(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Anything that can receive a report. `submit` is the only required method.

### *class* heed.sinks.base.SinkResult(`*`, ok, external_ref=None, url=None, detail=None, retry_after=None)

Bases: `BaseModel`

Outcome of routing a report to a sink.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### retry_after *: [float](https://docs.python.org/3/builtins/functions.html#float) | [None](https://docs.python.org/3/builtins/constants.html#None)*

Set with `ok=False` when the sink took nothing *because it is over a limit it
keeps for its destination*: the seconds after which the same report may be
sent again. The ingest endpoint answers it as a retryable 503, not as a
lost report.


# _autosummary/heed.sinks.category.html.md

# heed.sinks.category

A sink that sends each category of report to its own sink.

One widget and one [`Report`](_autosummary/heed.base.html.md#heed.base.Report) cover a bug, a feature request and a
question; the sink decides what each becomes. [`CategorySink`](_autosummary/heed.sinks.category.html.md#heed.sinks.category.CategorySink) is that decision as
data: bugs to the tracker, feature requests somewhere else (a second repo, a Discussions
sink, a store), anything unlisted to `default`. It is itself a sink, so it nests under
[`sinks_by_origin()`](_autosummary/heed.routing.html.md#heed.routing.sinks_by_origin) and under moderation like any other.

```pycon
>>> from heed.sinks import StoreSink
>>> bugs, ideas = StoreSink({}), StoreSink({})
>>> sink = CategorySink({"feature": ideas}, default=bugs)
>>> sink.sink_for("feature") is ideas and sink.sink_for("bug") is bugs
True
```

### Classes

| [`CategorySink`](_autosummary/heed.sinks.category.html.md#heed.sinks.category.CategorySink)(sinks, \*, default)   | Route by `report.category`; unlisted categories go to `default`.   |
|-------------------------------------------------------------------------------------|--------------------------------------------------------------------|

### *class* heed.sinks.category.CategorySink(sinks, `*`, default)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route by `report.category`; unlisted categories go to `default`.

#### acknowledge(report)

Hook called after a successful submit (default: no-op).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### find_duplicates(report)

Return likely duplicates of `report` (default: none).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]

#### is_composite_sink *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[[bool](https://docs.python.org/3/builtins/functions.html#bool)]* *= True*

Marks a sink that holds other sinks, so code walking a sink tree (the
held-report release guard) does not mistake any sink with a `sinks` method.

#### public_items(`*`, category=None)

Every distinct member sink’s public items (a shared link once).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### sink_for(category)

The sink that receives reports of `category`.

* **Return type:**
  [`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)

#### sinks()

Every distinct member sink, including the default.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Sink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.Sink)]


# _autosummary/heed.sinks.github.html.md

# heed.sinks.github

A sink that turns a report into a GitHub issue.

The issue-creating call is dependency-injected (`create_issue`) so the sink is
testable without network access and so the credential-brokering strategy (a GitHub App
minting short-lived installation tokens, or a server-side token) is pluggable. A
convenience factory builds a `create_issue` from a token via `ghapi` (lazy import,
the `github` extra).

Hard platform limit (see misc/docs/design.md): there is no GitHub API to attach an image
to an issue. Resolve a `screenshot_url` (committed-file / attachment-store URL) and
embed it in the body; base64 data-URIs do not render.

### Module Attributes

| [`DEFAULT_STATUS_LABELS`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.DEFAULT_STATUS_LABELS)          | Issue labels a maintainer applies to move an item along; the board reads them back.                                                                   |
|---------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DEFAULT_MAX_CREATES_PER_MINUTE`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.DEFAULT_MAX_CREATES_PER_MINUTE) | GitHub's secondary limits on content creation are 80 requests a minute and 500 an hour per account (docs.github.com, "Rate limits for the REST API"). |
| [`MAX_BOARD_PAGES`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.MAX_BOARD_PAGES)                | The most pages (of 100 issues) one board read will fetch.                                                                                             |
| [`DEFAULT_PUBLIC_LABEL`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.DEFAULT_PUBLIC_LABEL)           | A maintainer adds this label to put an item on the public board.                                                                                      |

### Functions

| [`github_sink_from_token`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.github_sink_from_token)(repo, token, \*\*kwargs)   | Build a GitHubIssuesSink that creates issues in `repo` ('owner/name').   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`neutralise_refs`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.neutralise_refs)(text)                             | Defuse GitHub `@mention`, `#123`, issue-URL and SHA references.          |
| [`render_issue_body`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.render_issue_body)(report, \*[, ...])              | Render a report as a GitHub-flavoured markdown issue body.               |

### Classes

| [`CategoryTreatment`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.CategoryTreatment)([labels, title_prefix, detail])   | What one category of report becomes as a GitHub issue.                     |
|------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`CreateThrottle`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.CreateThrottle)(limits, \*[, clock])                 | Sliding windows over issue creations: take one from every window, or none. |
| [`GitHubIssuesSink`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.GitHubIssuesSink)(create_issue, \*[, ...])           | Route a report to a GitHub issue via an injected `create_issue` callable.  |

### *class* heed.sinks.github.CategoryTreatment(labels=None, title_prefix='', detail=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one category of report becomes as a GitHub issue.

`detail="light"` is the feature-request intake: the idea and who asked, without
the browser/console/network dump or a screenshot, which say nothing about a wish.

### *class* heed.sinks.github.CreateThrottle(limits, \*, clock=<built-in function monotonic>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Sliding windows over issue creations: take one from every window, or none.

`limits` is `((max, window_seconds), ...)`. Nothing is consumed from any
window unless all have room, so a refusal by the longer window does not eat the
shorter one’s budget. Thread-safe. Share one instance among sinks that use the
same GitHub token so they share a budget.

```pycon
>>> t = CreateThrottle(((2, 60.0),), clock=iter([0, 1, 2, 61]).__next__)
>>> [t.acquire() for _ in range(3)]
[0.0, 0.0, 58.0]
```

#### acquire()

0 after taking a creation, else seconds until one is free (nothing taken).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### heed.sinks.github.DEFAULT_MAX_CREATES_PER_MINUTE *= 60*

GitHub’s secondary limits on content creation are 80 requests a minute and 500 an
hour per account (docs.github.com, “Rate limits for the REST API”). The sink stays
under them with headroom, since the same token may be used elsewhere.

### heed.sinks.github.DEFAULT_PUBLIC_LABEL *= 'public'*

A maintainer adds this label to put an item on the public board. Opt-in, because the
title of an unmoderated report must not reach a public page by default.

### heed.sinks.github.DEFAULT_STATUS_LABELS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Status](_autosummary/heed.base.html.md#heed.base.Status)]* *= {'duplicate': Status.duplicate, 'in progress': Status.started, 'planned': Status.planned, 'triaged': Status.triaged, 'wontfix': Status.declined}*

Issue labels a maintainer applies to move an item along; the board reads them back.

### *class* heed.sinks.github.GitHubIssuesSink(create_issue, \*, label_map=None, screenshot_url=None, treatments=None, list_issues=None, public_label='public', status_labels=None, allowed_report_labels=(), max_creates_per_minute=60, max_creates_per_hour=400, clock=<built-in function monotonic>, throttle=None)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Route a report to a GitHub issue via an injected `create_issue` callable.

`treatments` says, per category, the labels, a title prefix and how much context
the issue carries (`label_map` is the older labels-only spelling and still wins
for labels). With `list_issues` it can also read its issues back as a board’s
[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem) entries: only those carrying `public_label`, with
status from `status_labels` (or the issue’s closed state) and votes from the 👍
reactions.

#### public_items(`*`, category=None)

The board’s items: issues labelled `public_label`, as `PublicItem`.

Empty without `list_issues`. Only title, category, status, link, votes and
dates leave the sink: never an issue body (which holds the reporter’s
environment and identity).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`PublicItem`](_autosummary/heed.board.html.md#heed.board.PublicItem)]

#### treatment(category)

The treatment applied to reports of `category`.

* **Return type:**
  [`CategoryTreatment`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.CategoryTreatment)

### heed.sinks.github.MAX_BOARD_PAGES *= 10*

The most pages (of 100 issues) one board read will fetch.

### heed.sinks.github.github_sink_from_token(repo, token, \*\*kwargs)

Build a GitHubIssuesSink that creates issues in `repo` (‘owner/name’).

Requires the `github` extra. `token` is a server-side credential (a GitHub
App installation token or a PAT) — never shipped to the browser.

* **Return type:**
  [`GitHubIssuesSink`](_autosummary/heed.sinks.github.html.md#heed.sinks.github.GitHubIssuesSink)

### heed.sinks.github.neutralise_refs(text)

Defuse GitHub `@mention`, `#123`, issue-URL and SHA references.

A zero-width joiner after `@`/`#` stops GitHub notifying a user or cross-linking
an issue from the tracker’s account. Only the rendered issue is changed; the stored
report keeps the original text.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.sinks.github.render_issue_body(report, `*`, screenshot_url=None, light=False)

Render a report as a GitHub-flavoured markdown issue body.

`light` leaves out the environment, console and network (a feature request’s
intake; a screenshot the server kept is still linked): the idea, the page it came
from, and who asked.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)


# _autosummary/heed.sinks.store.html.md

# heed.sinks.store

A sink that persists reports into a Mapping (the default, dependency-free sink).

### Classes

| [`StoreSink`](_autosummary/heed.sinks.store.html.md#heed.sinks.store.StoreSink)(store)   | Persist each report as JSON into a dol-style store keyed by report id.   |
|---------------------------------------------------------------------|--------------------------------------------------------------------------|

### *class* heed.sinks.store.StoreSink(store)

Bases: [`BaseSink`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.BaseSink)

Persist each report as JSON into a dol-style store keyed by report id.

The zero-configuration default when no external sink (e.g. GitHub) is configured.
`store` is any `MutableMapping[str, str]` (a plain dict, a `dol` file store,
S3, …) — dependency-injected so the sink stays testable.

#### find_duplicates(report)

Cheap title-equality duplicate scan over stored reports.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`DupCandidate`](_autosummary/heed.sinks.base.html.md#heed.sinks.base.DupCandidate)]


# _autosummary/heed.storage.html.md

# heed.storage

Storage helpers — dol-backed stores for reports and binary attachments.

Stores are plain `MutableMapping``s, so the rest of heed never depends on a specific
backend. Defaults are in-memory; pass a directory to persist to the filesystem, or
inject any ``dol` store (S3, Mongo, …).

### Module Attributes

| [`CLAIMS_ATTR`](_autosummary/heed.storage.html.md#heed.storage.CLAIMS_ATTR)     | the store its reports are claimed in while `heed.routing.release_held` sends them.                   |
|------------------------------------------------------------------|------------------------------------------------------------------------------------------------------|
| [`CLAIM_MOVE_ATTR`](_autosummary/heed.storage.html.md#heed.storage.CLAIM_MOVE_ATTR) | the atomic move `heed.routing.release_held` claims its reports with (issue #24).                     |
| [`ClaimMove`](_autosummary/heed.storage.html.md#heed.storage.ClaimMove)       | take the report out of holding and put it under `claim_key` in the claims store, as one atomic step. |

### Functions

| [`carried_claim_move`](_autosummary/heed.storage.html.md#heed.storage.carried_claim_move)(holding_store)                | The claim move `holding_store` itself carries (set by `make_holding_store`), or None.                                                                        |
|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`make_attachment_store`](_autosummary/heed.storage.html.md#heed.storage.make_attachment_store)([rootdir, ...])            | A bytes store for attachments.                                                                                                                               |
| [`make_holding_store`](_autosummary/heed.storage.html.md#heed.storage.make_holding_store)([rootdir, delete_func])       | A report store for held reports, with a dedicated claims store beside it.                                                                                    |
| [`make_report_store`](_autosummary/heed.storage.html.md#heed.storage.make_report_store)([rootdir, delete_func])        | A text store for report JSON.                                                                                                                                |
| [`pop_claim_move`](_autosummary/heed.storage.html.md#heed.storage.pop_claim_move)(holding_store, report_id, ...)    | The atomic claim move for in-process stores: `dict.pop` is atomic, so of two threads releasing one report only one gets it.                                  |
| [`rename_claim_move`](_autosummary/heed.storage.html.md#heed.storage.rename_claim_move)(holding_store, report_id, ...) | The atomic claim move for file stores (`dol` `Files`/`TextFiles`) on one filesystem: `os.rename`, so of two processes releasing one report only one gets it. |

### heed.storage.CLAIMS_ATTR *= 'heed_claims'*

the store its
reports are claimed in while `heed.routing.release_held` sends them.

* **Type:**
  Attribute a holding store made by `make_holding_store` carries

### heed.storage.CLAIM_MOVE_ATTR *= 'heed_claim_move'*

the atomic move
`heed.routing.release_held` claims its reports with (issue #24).

* **Type:**
  Attribute a holding store made by `make_holding_store` carries

### heed.storage.ClaimMove

take the report out of
holding and put it under `claim_key` in the claims store, as one atomic step. Of
several concurrent moves of one report exactly one succeeds; the others raise
`KeyError` and change nothing. A crash leaves the report in at least one of the
two (`heed.routing.recover_claimed` handles a report in both). A release also puts a
report back with it, claims to holding: `move(claims_store, claim_key,
holding_store, report_id)`.

* **Type:**
  `move(holding_store, report_id, claims_store, claim_key)`

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### heed.storage.carried_claim_move(holding_store)

The claim move `holding_store` itself carries (set by `make_holding_store`),
or None. Only the store’s own attribute counts: a `dol` wrapper forwards
attribute lookups to the store it wraps, but its keys are not that store’s keys.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`None`](https://docs.python.org/3/builtins/constants.html#None)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.storage.make_attachment_store(rootdir=None, \*, delete_func=<built-in function remove>, follow_symlinks=False)

A bytes store for attachments. In-memory unless `rootdir` is given.

Deletion is permanent by default, for the reason given in `make_report_store`.
Reading a key whose file is a symlink leading outside `rootdir` raises
`KeyError`, so a misconfigured root cannot make the attachment route serve other
files; `follow_symlinks=True` opts out.

```pycon
>>> make_attachment_store()
{}
```

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.storage.make_holding_store(rootdir=None, \*, delete_func=<built-in function remove>)

A report store for held reports, with a dedicated claims store beside it.

`release_held` and `recover_claimed` find the claims store on the holding store
(`heed_claims`), so a release lists only the reports being released right now,
not every held report (issue #21), and nothing listing holding (a moderation view,
`StoreSink.find_duplicates`) ever sees a claim. With `rootdir`, claims live in a
sibling directory, `<rootdir>.claims` (a subdirectory would show up in the
holding store’s recursive listing). It also carries the atomic move a release claims
with (`heed_claim_move`: `os.rename` on disk, `dict.pop` in memory), so two
releases of one report at the same moment cannot both send it (issue #24).

```pycon
>>> held = make_holding_store()
>>> held["r1"] = "{}"
>>> list(held), dict(held.heed_claims)
(['r1'], {})
```

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.storage.make_report_store(rootdir=None, \*, delete_func=<built-in function remove>)

A text store for report JSON. In-memory unless `rootdir` is given.

Deleting a key removes the file for good (`os.remove`). dol’s own default moves it
to the OS trash, which would keep a copy of every deleted, claimed or released
report – and reports can carry personal data. Pass `delete_func` to opt back in.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

### heed.storage.pop_claim_move(holding_store, report_id, claims, claim_key)

The atomic claim move for in-process stores: `dict.pop` is atomic, so of two
threads releasing one report only one gets it.

```pycon
>>> held, claims = {"r1": "{}"}, {}
>>> pop_claim_move(held, "r1", claims, "r1--token")
>>> held, claims
({}, {'r1--token': '{}'})
>>> pop_claim_move(held, "r1", claims, "r1--other")
Traceback (most recent call last):
  ...
KeyError: 'r1'
```

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.storage.rename_claim_move(holding_store, report_id, claims, claim_key)

The atomic claim move for file stores (`dol` `Files`/`TextFiles`) on one
filesystem: `os.rename`, so of two processes releasing one report only one gets
it. Raises `FileNotFoundError` if the claims directory is missing, and refuses
(`ValueError`) a store whose keys do not resolve to absolute paths under its
`rootdir` (e.g. one wrapped by a key codec) or a held report that is a symlink.
On Windows a rename of a file open elsewhere raises `PermissionError`; the report
stays held.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)


# _autosummary/heed.threads.html.md

# heed.threads

Comment threads: a persistent, public, append-mostly conversation per key.

A *thread* is the list of comments left under one thing (a review page, a video, a
document). Anyone who can reach the thread can read it and add to it; only a
moderator can delete. This module is the reusable core of that mechanism, independent
of what the thread is attached to (`heed.review` attaches it to a media page):

- [`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment) / [`CommentSubmission`](_autosummary/heed.threads.html.md#heed.threads.CommentSubmission) – the stored comment and what an
  untrusted client may send (a name, a body, optionally a position in a media item:
  `at_ms`, integer milliseconds, and `media`, the item’s name).
- [`add_comment()`](_autosummary/heed.threads.html.md#heed.threads.add_comment), [`list_comments()`](_autosummary/heed.threads.html.md#heed.threads.list_comments), [`delete_comment()`](_autosummary/heed.threads.html.md#heed.threads.delete_comment) – pure
  functions over ONE thread’s store, a `MutableMapping` of `{comment_id}.json`
  keys, so a `dict`, a folder or an S3 `dol` store all work.
- *Threads* are a callable `thread -> store`: [`memory_threads()`](_autosummary/heed.threads.html.md#heed.threads.memory_threads) (dicts) or
  [`folder_threads()`](_autosummary/heed.threads.html.md#heed.threads.folder_threads) (one folder per thread), so reading a thread never lists
  > any other thread.
- [`make_thread_router()`](_autosummary/heed.threads.html.md#heed.threads.make_thread_router) – `GET`/`POST` `/threads/{thread}` and
  `DELETE /threads/{thread}/{comment_id}`, hardened like heed’s ingest endpoint
  (per-IP and per-thread rate limits, per-thread cap, honeypot, body cap, strict
  validation).

Who may reach a thread is the host’s decision, passed in as `thread_exists`: an
unknown thread is a 404, so a thread keyed by an unguessable id is a capability.

```pycon
>>> store = {}
>>> sub = CommentSubmission(author="Noel", body="Nice cut", at_ms=1500)
>>> c = add_comment(store, "t1", sub)
>>> [(x.author, x.body, x.at_ms) for x in list_comments(store)]
[('Noel', 'Nice cut', 1500)]
>>> delete_comment(store, c.id)
True
>>> list_comments(store)
[]
```

### Module Attributes

| [`MEDIA_NAME_PATTERN`](_autosummary/heed.threads.html.md#heed.threads.MEDIA_NAME_PATTERN)      | a plain file name, no path.                                                                                                      |
|--------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| [`ID_PATTERN`](_autosummary/heed.threads.html.md#heed.threads.ID_PATTERN)              | no separators, no dots.                                                                                                          |
| [`MODERATE_HEADER`](_autosummary/heed.threads.html.md#heed.threads.MODERATE_HEADER)         | a cross-site form cannot set it.                                                                                                 |
| [`MIN_TOKEN_LENGTH`](_autosummary/heed.threads.html.md#heed.threads.MIN_TOKEN_LENGTH)        | it guards deletion and the owner badge.                                                                                          |
| [`THREAD_RESPONSE_HEADERS`](_autosummary/heed.threads.html.md#heed.threads.THREAD_RESPONSE_HEADERS) | never cached, never indexed.                                                                                                     |
| [`MODERATOR_TOKEN_HEADER`](_autosummary/heed.threads.html.md#heed.threads.MODERATOR_TOKEN_HEADER)  | The header a moderator's browser sends with the secret (see [`token_moderator()`](_autosummary/heed.threads.html.md#heed.threads.token_moderator)). |

### Functions

| [`add_comment`](_autosummary/heed.threads.html.md#heed.threads.add_comment)(store, thread, submission, \*[, ...])   | Store `submission` in `thread`'s `store`; return the stored comment.         |
|------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`count_comments`](_autosummary/heed.threads.html.md#heed.threads.count_comments)(store)                               | How many comments a thread holds (without parsing them).                     |
| [`delete_comment`](_autosummary/heed.threads.html.md#heed.threads.delete_comment)(store, comment_id)                   | Delete one comment; `False` if there was none (or the id is invalid).        |
| [`email_moderator`](_autosummary/heed.threads.html.md#heed.threads.email_moderator)(emails)                             | A moderator check passing requests whose authenticated email is in `emails`. |
| [`folder_threads`](_autosummary/heed.threads.html.md#heed.threads.folder_threads)(rootdir)                             | Threads as folders: `<rootdir>/<thread>/<comment_id>.json`.                  |
| [`list_comments`](_autosummary/heed.threads.html.md#heed.threads.list_comments)(store)                                | A thread's comments, oldest first.                                           |
| [`make_thread_router`](_autosummary/heed.threads.html.md#heed.threads.make_thread_router)([threads, thread_exists, ...])   | The HTTP surface of comment threads (`threads`: thread id -> its store).     |
| [`memory_threads`](_autosummary/heed.threads.html.md#heed.threads.memory_threads)()                                    | Threads held in dicts, one per thread (tests, single-process demos).         |
| [`new_comment_id`](_autosummary/heed.threads.html.md#heed.threads.new_comment_id)(\*[, clock])                         | A comment id that sorts by creation time (ms, zero-padded) then at random.   |
| [`no_moderator`](_autosummary/heed.threads.html.md#heed.threads.no_moderator)(request)                               | The default moderator check: nobody may delete over HTTP (use the CLI).      |
| [`read_capped`](_autosummary/heed.threads.html.md#heed.threads.read_capped)(request, cap, \*[, what])               | The request body, refusing (413) anything over `cap` bytes while streaming.  |
| [`token_moderator`](_autosummary/heed.threads.html.md#heed.threads.token_moderator)(token, \*[, also])                  | A moderator check that needs a secret the owner types in, not a login.       |
| [`valid_id`](_autosummary/heed.threads.html.md#heed.threads.valid_id)(value)                                     | Whether `value` is a safe thread or comment id.                              |

### Classes

| [`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)(\*, author, body[, at_ms, media, ...])    | A stored comment: the submission plus a server-assigned id, time and role.   |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| [`CommentSubmission`](_autosummary/heed.threads.html.md#heed.threads.CommentSubmission)(\*, author, body[, at_ms, ...]) | What a visitor may send: a name, a comment, and optionally a media position. |

### *class* heed.threads.Comment(`*`, author, body, at_ms=None, media=None, id, thread, created_at, moderator=False)

Bases: [`CommentSubmission`](_autosummary/heed.threads.html.md#heed.threads.CommentSubmission)

A stored comment: the submission plus a server-assigned id, time and role.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

#### moderator *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

the page marks it, so a name cannot pass
for the owner’s.

* **Type:**
  Posted by a moderator (the owner)

### *class* heed.threads.CommentSubmission(`*`, author, body, at_ms=None, media=None)

Bases: `BaseModel`

What a visitor may send: a name, a comment, and optionally a media position.

#### model_config *: [ClassVar](https://docs.python.org/3/library/typing.html#typing.ClassVar)[ConfigDict]* *= {}*

Configuration for the model, should be a dictionary conforming to [`ConfigDict`][pydantic.config.ConfigDict].

### heed.threads.ID_PATTERN *= '^[A-Za-z0-9_-]{1,64}$'*

no separators, no dots.

* **Type:**
  Thread and comment ids are URL- and path-safe

### heed.threads.MEDIA_NAME_PATTERN *= '^[A-Za-z0-9][A-Za-z0-9._ -]\*$'*

a plain file name, no path.

* **Type:**
  Which media item a timed comment refers to

### heed.threads.MIN_TOKEN_LENGTH *= 16*

it guards deletion and the owner badge.

* **Type:**
  Shortest accepted moderator token

### heed.threads.MODERATE_HEADER *= 'X-Heed-Moderate'*

a cross-site form cannot set it.

* **Type:**
  The header a moderator’s DELETE must carry

### heed.threads.MODERATOR_TOKEN_HEADER *= 'X-Heed-Moderator-Token'*

The header a moderator’s browser sends with the secret (see [`token_moderator()`](_autosummary/heed.threads.html.md#heed.threads.token_moderator)).

### heed.threads.THREAD_RESPONSE_HEADERS *= {'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex, nofollow'}*

never cached, never indexed.

* **Type:**
  Headers on every thread response

### heed.threads.add_comment(store, thread, submission, `*`, moderator=False)

Store `submission` in `thread`’s `store`; return the stored comment.

* **Return type:**
  [`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)

### heed.threads.count_comments(store)

How many comments a thread holds (without parsing them).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.threads.delete_comment(store, comment_id)

Delete one comment; `False` if there was none (or the id is invalid).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### heed.threads.email_moderator(emails)

A moderator check passing requests whose authenticated email is in `emails`.

It reads `request.state.user_email`, which an auth middleware sets (enlace_auth
does, on public apps too, when the visitor has a session).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`Request`], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### heed.threads.folder_threads(rootdir)

Threads as folders: `<rootdir>/<thread>/<comment_id>.json`.

Deletion is permanent (comments carry names), as in
[`heed.storage.make_report_store()`](_autosummary/heed.storage.html.md#heed.storage.make_report_store).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)]

### heed.threads.list_comments(store)

A thread’s comments, oldest first. Unreadable entries are skipped.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Comment`](_autosummary/heed.threads.html.md#heed.threads.Comment)]

### heed.threads.make_thread_router(threads=None, \*, thread_exists=<function valid_id>, is_moderator=<function no_moderator>, rate_limiter=None, rate_limit_per_minute=10, thread_rate_limiter=None, thread_rate_limit_per_hour=120, max_comments_per_thread=500, trusted_proxies=(), honeypot_field='website', on_comment=None, thread_gate=None)

The HTTP surface of comment threads (`threads`: thread id -> its store).

`GET /threads/{thread}` lists, `POST /threads/{thread}` adds (a JSON body:
`author`, `body`, optional `at_ms` and `media`),
`DELETE /threads/{thread}/{id}` deletes when `is_moderator(request)` and the
request carries the `X-Heed-Moderate` header. A thread for which
`thread_exists` is false answers 404 to everything, which is how a host makes
threads capabilities; `thread_gate(request, thread)` is called on every request
to an existing thread and raises `HTTPException` to refuse it (a password, say).
A filled `honeypot_field` is accepted silently and
stored nowhere. Behind a reverse proxy, set `trusted_proxies` or every visitor
shares the proxy’s rate-limit bucket.

```pycon
>>> from fastapi import FastAPI
>>> from fastapi.testclient import TestClient
>>> app = FastAPI(); app.include_router(make_thread_router())
>>> client = TestClient(app)
>>> client.post("/threads/t1", json={"author": "Thor", "body": "hi"}).status_code
201
>>> [c["body"] for c in client.get("/threads/t1").json()["comments"]]
['hi']
```

* **Return type:**
  `APIRouter`

### heed.threads.memory_threads()

Threads held in dicts, one per thread (tests, single-process demos).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)]

### heed.threads.new_comment_id(\*, clock=<built-in function time>)

A comment id that sorts by creation time (ms, zero-padded) then at random.

```pycon
>>> a, b = new_comment_id(clock=lambda: 1.0), new_comment_id(clock=lambda: 2.0)
>>> a < b and len(a) == len(b)
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.threads.no_moderator(request)

The default moderator check: nobody may delete over HTTP (use the CLI).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *async* heed.threads.read_capped(request, cap, `*`, what='Comment')

The request body, refusing (413) anything over `cap` bytes while streaming.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### heed.threads.token_moderator(token, `*`, also=None)

A moderator check that needs a secret the owner types in, not a login.

On an origin shared with other apps, a session cookie is ambient authority: any
script running there while the owner is logged in can call the API *as* the owner.
A secret in a request header is not ambient (the review page keeps it in memory,
never in storage), so such a script can neither delete comments nor post badged as
the owner. `also` (e.g. [`email_moderator()`](_autosummary/heed.threads.html.md#heed.threads.email_moderator)) is required too, when given.

Use a random token (`secrets.token_urlsafe(24)`). This raises the bar, it is not a
wall: a hostile script on the same origin can still open the review page in a frame
and hook it before the owner types the token, or phish with its own prompt. A
dedicated origin for the review app is the real fix.

```pycon
>>> from types import SimpleNamespace as NS
>>> check = token_moderator("s3cret-token-value")
>>> check(NS(headers={"X-Heed-Moderator-Token": "s3cret-token-value"}))
True
>>> check(NS(headers={}))
False
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`Request`], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### heed.threads.valid_id(value)

Whether `value` is a safe thread or comment id.

```pycon
>>> valid_id("abc_DEF-1"), valid_id("../x"), valid_id("a.json")
(True, False, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)


# _autosummary/heed.widget.html.md

# heed.widget

Serve the embeddable widget, and state the contract it is built against.

The widget (TypeScript sources under `widget/` at the repository root) is built into
`heed/static/widget/` and shipped inside the Python package, so the backend that
receives reports can also serve the script that sends them: one host, no CDN, no npm
install for the embedding site.

Two things live here:

* [`make_widget_router()`](_autosummary/heed.widget.html.md#heed.widget.make_widget_router) serves the built files. Only the names listed in the
  build’s `manifest.json` are served (no path ever reaches the filesystem), with
  headers that let any site load them (`Access-Control-Allow-Origin: *` and
  `Cross-Origin-Resource-Policy: cross-origin`, needed for Subresource Integrity and
  for pages with COEP) and long-lived caching for content-hashed names.
* [`widget_contract()`](_autosummary/heed.widget.html.md#heed.widget.widget_contract) is the single source of truth for what the widget sends:
  the form field names the ingest route reads and the limits `base.py` enforces.
  `widget/src/contract.gen.ts` is generated from it (`python -m heed.widget
  contract`) and a test fails when the two drift.

```pycon
>>> c = widget_contract()
>>> c["fields"]["title"], c["limits"]["title_chars"]
('title', 300)
```

### Functions

| [`load_widget_manifest`](_autosummary/heed.widget.html.md#heed.widget.load_widget_manifest)([asset_dir])   | The build's manifest: `{"version", "entries", "files": {name: {...}}}`.     |
|--------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`main`](_autosummary/heed.widget.html.md#heed.widget.main)([argv])                        | `python -m heed.widget contract`: print the generated TypeScript contract.  |
| [`make_widget_router`](_autosummary/heed.widget.html.md#heed.widget.make_widget_router)(\*[, asset_dir]) | A router serving the built widget at `GET /widget/{name}`.                  |
| [`render_contract_ts`](_autosummary/heed.widget.html.md#heed.widget.render_contract_ts)([contract])      | The TypeScript module `widget/src/contract.gen.ts` (generated, not edited). |
| [`widget_contract`](_autosummary/heed.widget.html.md#heed.widget.widget_contract)([config])           | What the widget sends and the limits it must respect (from heed's SSOT).    |

### heed.widget.load_widget_manifest(asset_dir=None)

The build’s manifest: `{"version", "entries", "files": {name: {...}}}`.

Returns an empty file list when the widget has not been built (a source checkout
that never ran `npm run build`), so the backend still starts.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### heed.widget.main(argv=None)

`python -m heed.widget contract`: print the generated TypeScript contract.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### heed.widget.make_widget_router(`*`, asset_dir=None)

A router serving the built widget at `GET /widget/{name}`.

Include it beside [`heed.make_router()`](_autosummary/heed.html.md#heed.make_router) (`make_app` does) so the widget is
served from the same host that receives its reports. `asset_dir` defaults to the
files shipped in the package; point it elsewhere to serve another build.

* **Return type:**
  `APIRouter`

### heed.widget.render_contract_ts(contract=None)

The TypeScript module `widget/src/contract.gen.ts` (generated, not edited).

```pycon
>>> render_contract_ts().splitlines()[0].startswith("// Generated")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### heed.widget.widget_contract(config=None)

What the widget sends and the limits it must respect (from heed’s SSOT).

`config` supplies the server-configurable names (honeypot, bot token field) and
the screenshot cap; their defaults are what the widget assumes unless an embedder
overrides them.

```pycon
>>> widget_contract()["categories"]
['bug', 'feature', 'question', 'other']
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]


# ai-agents.html.md

# For AI agents

`heed-feedback` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `heed-review`

Publish media (a video, audio takes, images) as a public review page with a persistent comment thread under it, send the link to someone who has no account (a writer, a client, a collaborator), and read their comments back so you can act on them. Use when the user asks for “a page where X can comment on the video”, “get feedback from  on this cut”, “let them pick a voice in the comments”, “a review link”, “share this for comments”, “what did  say about the video”, or when a published review page needs a new cut on the same link. Not for the owner’s private reading (that is annals-publish).

```bash
gh skill install i2mint/heed heed-review --agent claude-code
```

Source: [`heed/data/skills/heed-review`](https://github.com/i2mint/heed/tree/HEAD/heed/data/skills/heed-review) (bundled with the pip package).

The bundled skills are also on disk after `pip install heed-feedback`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Instruction files

Files agents read before working in this repository.

- [`CLAUDE.md`](https://github.com/i2mint/heed/tree/HEAD/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://i2mint.github.io/heed/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`heed-feedback.md`](https://i2mint.github.io/heed/heed-feedback.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://i2mint.github.io/heed/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-29 19:42 UTC** from commit 8beccd2 on branch main, for **heed-feedback 0.0.1** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 8beccd28fb433c03646679a361d3e9e4417bcd3f |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/heed           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/heed                                                                   |
| Run          | 52598853926                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 8beccd28fb433c03646679a361d3e9e4417bcd3f (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #006d48                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

heed-feedback is not on PyPI.

## Reproduce

```bash
git clone https://github.com/i2mint/heed && cd heed
git checkout 8beccd28fb433c03646679a361d3e9e4417bcd3f
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


