# heed.connector

Feedback from inside an assistant conversation: one tool any MCP connector adds.

A person using a connector in Claude (claude.ai, Claude Desktop, Claude Code) says
“wait, that’s not right”, or “that’s exactly what I needed”. The assistant calls
`give_feedback`; the person sees the exact text that would be sent, and the name it
is sent under, and says yes or no; on yes it becomes a heed [`Report`](heed.base.html.md#heed.base.Report),
through the same pipeline as a widget report
([`heed.pipeline.process_submission()`](heed.pipeline.html.md#heed.pipeline.process_submission): validation, then your moderator if you pass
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
feeds a [`RecentCalls`](#heed.connector.RecentCalls) buffer from its usage logger, the last few tool calls of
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
stricter [`heed.redact.redact_text()`](heed.redact.html.md#heed.redact.redact_text) applies. The preview also says whose name it is
sent under (`include_caller=False` attaches none) and that a technical session id goes
with it; nothing else is stored.

**Retention.** Reports in the default store older than `retention_days` (365 by
default) are deleted at each send; [`reports_of()`](#heed.connector.reports_of) and [`forget()`](#heed.connector.forget) find and delete
one person’s reports (access and erasure requests). A deploying operator is the
controller of this data: see the README’s “Before you deploy”.

Feedback becomes score lines for a monitoring loop with [`heed.scores.score_lines()`](heed.scores.html.md#heed.scores.score_lines).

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

| [`KINDS`](#heed.connector.KINDS)                               | kind -> (heed category, score value).                                                                                                                                                                                                                                                                |
|--------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FEEDBACK_INSTRUCTIONS`](#heed.connector.FEEDBACK_INSTRUCTIONS)               | The instructions for the default consent mode (`"elicit"`).                                                                                                                                                                                                                                          |
| [`RECENT_CALLS`](#heed.connector.RECENT_CALLS)                        | a server feeds it from its usage logger.                                                                                                                                                                                                                                                             |
| [`give_feedback`](#heed.connector.give_feedback)([kind, summary, ...]) | The tool for `'module:function'` refs (`"heed.connector:give_feedback"`), configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`). |

### Functions

| [`default_feedback_dir`](#heed.connector.default_feedback_dir)(server)                    | Where reports go by default: `$XDG_DATA_HOME/heed/feedback/<server>`.                                                                                                                                                                                                                                |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`feedback_instructions`](#heed.connector.feedback_instructions)([consent])                | Lines for the connector's `instructions`: when to offer the tool, and how.                                                                                                                                                                                                                           |
| [`feedback_tool_from_env`](#heed.connector.feedback_tool_from_env)(\*[, defaults, name])    | The environment-configured tool, with what only code can give it.                                                                                                                                                                                                                                    |
| [`forget`](#heed.connector.forget)(store, caller)                           | Delete every report filed under `caller` (an erasure request); the count.                                                                                                                                                                                                                            |
| [`give_feedback`](#heed.connector.give_feedback)([kind, summary, ...])             | The tool for `'module:function'` refs (`"heed.connector:give_feedback"`), configured from the environment (`HEED_FEEDBACK_SERVER`, `HEED_FEEDBACK_VERSION`, `HEED_FEEDBACK_CONSENT`, `HEED_FEEDBACK_OPERATOR`, `HEED_FEEDBACK_DIR`, `HEED_FEEDBACK_INCLUDE_CALLER`, `HEED_FEEDBACK_RETENTION_DAYS`). |
| [`mk_feedback_tool`](#heed.connector.mk_feedback_tool)([sink, version, consent, ...]) | A `give_feedback` tool for an MCP server, as an async function.                                                                                                                                                                                                                                      |
| [`prune`](#heed.connector.prune)(store, \*, older_than_days[, now])        | Delete reports created more than `older_than_days` ago; the count.                                                                                                                                                                                                                                   |
| [`reports_of`](#heed.connector.reports_of)(store, caller)                       | Every report filed under `caller` (an access request), as JSON-ready dicts.                                                                                                                                                                                                                          |

### Classes

| [`Context`](#heed.connector.Context)()                            | Stand-in so the tool can be called as a plain function without fastmcp.   |
|---------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| [`RecentCalls`](#heed.connector.RecentCalls)(\*[, per_key, max_keys]) | The last tool calls per MCP session and per caller, in memory only.       |

### *class* heed.connector.Context

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Stand-in so the tool can be called as a plain function without fastmcp.

### heed.connector.FEEDBACK_INSTRUCTIONS *= '\\n\\n\*\*Feedback.\*\* When the person says an answer is wrong ("no, that\\'s not right", "that\\'s not what I asked"), that something failed, or that something was exactly right, offer to pass it on with \`give_feedback\`: kind \`correction\`, \`problem\`, \`praise\`, \`idea\` or \`question\`. Write what happened and what was expected in plain words; put the person\\'s own words in \`user_words\` only if they agree to share them; never include client names, personal details or document content they did not ask to share. When it is about one answer that carried an id (\`request_id\`), pass that id as \`about_call\`. Nothing is sent without the person\\'s yes: their app may ask them directly; otherwise the call returns a preview: show the person the exact text and the line saying who it is sent as, and ask. Call again with the \`confirm\` token only after a clear yes.'*

The instructions for the default consent mode (`"elicit"`).

### heed.connector.KINDS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[Category](heed.base.html.md#heed.base.Category), [int](https://docs.python.org/3/builtins/functions.html#int)]]* *= {'correction': (Category.bug, -1), 'idea': (Category.feature, 0), 'praise': (Category.other, 1), 'problem': (Category.bug, -1), 'question': (Category.question, 0)}*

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
`recent_calls` (default [`RECENT_CALLS`](#heed.connector.RECENT_CALLS)). `defaults` (`server`,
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
  * **sink** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sink`](heed.sinks.base.html.md#heed.sinks.base.Sink)]) – where reports go (any heed sink: `StoreSink`, `GitHubIssuesSink`,
    `CategorySink`). Default: report files under
    [`default_feedback_dir()`](#heed.connector.default_feedback_dir) (or `$HEED_FEEDBACK_DIR`), created on the
    first send.
  * **server** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s name, stamped on every report.
  * **version** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – the connector’s version, stamped on every report.
  * **consent** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `"elicit"` (default), `"preview"` or `"none"` (see the module).
  * **recent_calls** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`RecentCalls`](#heed.connector.RecentCalls)]) – a [`RecentCalls`](#heed.connector.RecentCalls) the server’s usage logger feeds; its last
    calls for the session or caller are attached (names and outcomes only).
  * **caller** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – who is calling; default the verified OAuth token’s e-mail or subject.
  * **redactor** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]) – masks text before the preview. Default: secrets and personal data
    go, record ids and version numbers stay (see the module); with `consent`
    `"none"`, [`heed.redact.redact_text()`](heed.redact.html.md#heed.redact.redact_text), which masks more.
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
  * **submit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – the pipeline (default [`heed.pipeline.process_submission()`](heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **pipeline_options** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]) – more keywords for the pipeline: `moderator`,
    `holding_sink`, `config` (see [`heed.pipeline.process_submission()`](heed.pipeline.html.md#heed.pipeline.process_submission)).
  * **rate_limit** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`float`](https://docs.python.org/3/builtins/functions.html#float)]]) – `(items, seconds)` one caller may send (per process), or
    `None`.
  * **elicit_timeout_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – how long to wait for the person’s answer to the client’s
    dialog before falling back to a preview.
  * **include_caller** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – store the caller’s sign-in name with each report (the
    preview says so). Default: only in a [`StoreSink`](heed.sinks.store.html.md#heed.sinks.store.StoreSink)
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

Use [`feedback_instructions()`](#heed.connector.feedback_instructions) with the same `consent` for the server’s
instructions.

### heed.connector.prune(store, `*`, older_than_days, now=None)

Delete reports created more than `older_than_days` ago; the count.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### heed.connector.reports_of(store, caller)

Every report filed under `caller` (an access request), as JSON-ready dicts.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]
