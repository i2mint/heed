# heed

**Embeddable, no-install, framework-agnostic end-user feedback** — a drop-in widget
that lets *any visitor* of your deployed web app report a bug or request a feature,
with useful context gathered automatically, routed to a pluggable backend (GitHub
Issues first). Works standalone; integrates cleanly with
[`enlace`](https://github.com/i2mint/enlace) as an optional add-on, and never needs an
enlace platform to run. It only reuses enlace's stdlib-only rate-limit helpers, though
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

The widget's category picker sets `Report.category`; the sink decides what each category becomes:

```python
from heed import CategorySink, CategoryTreatment, GitHubIssuesSink, github_sink_from_token

issues = github_sink_from_token("myorg/myapp", token)   # bug -> labelled issue with full context;
                                                          # feature/question -> light issue (no env dump)
ideas = github_sink_from_token("myorg/ideas", token, public_label="board")
sink = CategorySink({"feature": ideas}, default=issues)  # or route a category to another sink
```

`GitHubIssuesSink(treatments={Category.feature: CategoryTreatment(("idea",), title_prefix="[idea] ")})` changes labels, title prefix and `detail` ("full" | "light") per category. For a future public board, sinks that can list their items implement `public_items()`; the GitHub sink returns issues a maintainer labelled `public` as `PublicItem`s (title, category, status from labels or issue state, link, 👍 votes, dates, never the issue body or the reporter; the item's link opens the issue itself, so keep the tracker public-safe), and for feature and question reports the server also drops the screenshot, console, network and browser details (`HeedConfig.light_categories`). `heed.roadmap(items)` / `heed.changelog(items)` are the two views over them.

## Embedding the widget

The backend serves the widget too, so a site adds one tag:

```html
<script async src="https://feedback.example/heed/widget/heed.js"></script>
```

Options (`data-*` or `heed.init({...})`), the `heed` API, the React wrapper, screenshots and their masking, pinning a build with SRI, events, theming and CSP notes: [`widget/README.md`](widget/README.md).

## Feedback from inside a conversation (MCP connectors)

A person using your MCP connector in Claude says "no, that's wrong" or "that's exactly it". Give the connector one more tool and that becomes a report, with the person's yes (the `mcp` extra):

```python
from heed.connector import mk_feedback_tool, feedback_instructions
from py2mcp import mk_mcp_server

feedback = mk_feedback_tool(server="my-connector", version="1.2.0")   # reports under ~/.local/share/heed/feedback/my-connector
mcp = mk_mcp_server([*my_tools, feedback], instructions=MY_RULES + feedback_instructions())
```

Or, from `'module:function'` refs, `"heed.connector:give_feedback"`, configured by `HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`.

- **Kinds:** `correction`, `problem`, `praise`, `idea`, `question`. A report is labelled `feedback:<kind>` and `via:assistant` (with `GitHubIssuesSink`, list them in `allowed_report_labels`, or the tracker drops them).
- **Consent per item:** by default the server asks the person itself through their client (MCP elicitation); a client that cannot ask, or a person who does not answer in time, gets a preview instead: the exact text, the name it is sent under, and a `confirm` token, which a second call needs before anything is sent. `consent="none"` sends at once, only what the person asked to pass on; the tool's description and `feedback_instructions("none")` then say so. A preview's yes is the assistant's report of the person's answer, and the stored text says which kind of yes it got. Previews wait in this process's memory: with several workers or replicas, pass `pending=` a store they share.
- **Context, kept small:** a connector sees no conversation, only the calls made to it. The report carries the server and its version, the caller from the verified OAuth token (by default only into a store of your own: a sink you pass, such as an issue tracker, gets no name unless `include_caller=True`), the transport session when there is one, and, if the server feeds a `RecentCalls` buffer from its usage logger (`py2mcp.usage.UsageLogger(RecentCalls(), include_args=False)` keeps nothing on disk), the last few tool calls (names and outcomes, never arguments). Text is masked (e-mail addresses, tokens) before the person sees it.
- **Tied to the answer it is about:** when your tools return an id with each answer (a `request_id`), the assistant passes the one the note is about as `about_call`; give `facts=` a function from that id to what the server itself recorded about the answer (the data snapshot, the version of the part that answered), and those facts are stored with the report and listed in the preview. Only the id comes from the assistant, and `about_call_pattern=` (the shape of your ids) drops anything else before the preview. `feedback_tool_from_env(defaults={...}, facts=...)` is the env-configured tool with those code-only options.
- **Same pipeline as the widget:** the report goes through `heed.pipeline.process_submission` into any sink (files by default; `GitHubIssuesSink`, `CategorySink`), with your moderator if you pass `pipeline_options={"moderator": ..., "holding_sink": ...}`, and the queue's triage and dedup (`heed.mcp`) apply. One caller may send 30 items an hour (`rate_limit=`). Assistant-written text is quoted in the body, so it cannot pose as the report's own fields.
- **Retention, access, erasure:** the default store deletes reports older than `retention_days` (365) at each send; `reports_of(store, caller)` and `forget(store, caller)` answer a person's access and erasure requests. A sink you pass (an issue tracker) keeps its own policy, and `forget`/`reports_of` cannot reach it: with `GitHubIssuesSink` on a public repository the person's words are published, and the preview says so (`destination=` sets that wording).
- **For a monitoring loop:** `HEED_SCORES_SALT=<secret> heed-feedback scores REPORT_DIR` prints one score line per report (JSON lines: `name`, `value` -1/0/+1, `label`, `annotator_kind: HUMAN`, system, version, tool, keyed hashes of the caller and session), never the text. The salt is required: an unkeyed hash of an e-mail is reversible by anyone with a list of names, and whoever holds the key can still re-identify people (pseudonymous, not anonymous).

**Before you deploy** (facts, not legal advice). These reports hold a person's name (their sign-in e-mail) and their words, so the GDPR applies. The organisation whose people use the connector, which decides why feedback is collected, is the controller. Whoever hosts it for them is usually their processor, under a data processing agreement, and becomes a controller for any use of its own, such as improving a product across clients, so keep that to aggregates. The controller needs a line in its record of processing, a short notice the users see before they use the tool, a retention period, and a way to answer access and erasure requests (above). The person's yes on each item is a safeguard, not the legal basis: at work consent is rarely freely given, so the basis is usually legitimate interest, and the dialog is best not called "consent". A note a person writes and chooses to send is, on the better reading, not monitoring; a per-person trail of tool calls, or full conversation logs joined to a person, can be, and in France that needs the works council (CSE) consulted and staff informed before it starts. Where named feedback is not needed, set `include_caller=False`.

## Review pages: media with a comment thread under it

Publish a video, audio takes or images and get a link; whoever has it watches, reads the comments and adds their own (a name per comment, optionally pinned to a moment in the media), without an account:

```bash
heed-feedback review publish cut1.mp4 --title "Cut 1" --note-file notes.md   # prints the link
heed-feedback review publish cut2.mp4 --to <page-id>                          # a new cut, same link and thread
heed-feedback review comments <page-id> --json                                # read the feedback back
heed-feedback review publish cut2.mp4 --to <page-id> --password-file pw.txt --expires 7d   # gate it (the gate extra)
heed-feedback review revoke <page-id>                                          # end the link for everyone
```

A link sent to a client can carry a password, an expiry and a revoke (`heed.review_access`, on [caplinks](https://github.com/i2mint/caplinks); the `gate` extra): the page answers 401 until unlocked with the password (a cookie; wrong tries limited per client and per page), 410 once expired, 404 once revoked, and pages without any of it stay open as before. The link is a capability (128 random bits in the URL fragment); the thread endpoint is rate-limited, capped and honeypotted. Serve it with `make_review_app(rootdir, is_moderator=email_moderator([...]))`, or `heed-feedback review serve`. On an origin shared with other apps, a login is ambient authority (any script there acts as the owner), so require a typed-in secret instead: `is_moderator=token_moderator(secret, also=email_moderator([...]))` (`heed-feedback review serve --moderator-token-env VAR`); the review page's *Moderate* button asks for it and keeps it in memory only. A dedicated origin (e.g. `review.<domain>`) is the stronger fix and is a deployment decision. The reusable part is `heed.threads` (a hardened comment thread per key, `make_thread_router`); `heed.review` is one consumer of it. Agents: the shipped skill `heed/data/skills/heed-review`. Rationale: [`misc/docs/adr/0001-review-pages-and-comment-threads-live-in-heed.md`](misc/docs/adr/0001-review-pages-and-comment-threads-live-in-heed.md).

## Documents

- [`misc/docs/research-report.md`](misc/docs/research-report.md) — the competitive
  landscape: what to reuse / steal / avoid, design patterns, and gotchas (deep
  research with adversarial verification).
- [`misc/docs/design.md`](misc/docs/design.md) — architecture, the data model, the
  sink interface, and the spectrum of approaches with pros/cons.
- [`misc/docs/embedding-security.md`](misc/docs/embedding-security.md) — hardening knobs for operators and CSP guidance for sites that embed the widget.

---

*Author: Thor Whalen. License: Apache-2.0.*
