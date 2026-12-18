# heed.scores

Feedback as score lines, for a monitoring loop to count.

A monitoring loop (measure, analyse, plan, execute) reads numbers with their `n`,
not issue bodies. [`score_lines()`](#heed.scores.score_lines) turns stored reports into one flat JSON-ready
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

| [`KIND_VALUES`](#heed.scores.KIND_VALUES)   | kind -> value; kept equal to `heed.connector.KINDS` (checked by a test).   |
|----------------------------------------------------------------|----------------------------------------------------------------------------|

### Functions

| [`caller_key`](#heed.scores.caller_key)(caller, \*, salt)                     | A short keyed hash of the caller (`""` for none): countable, not readable.                                                                  |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| [`from_assistant`](#heed.scores.from_assistant)(report)                           | Whether [`heed.connector`](heed.connector.html.md#module-heed.connector) filed `report` (read from server-set fields). |
| [`main`](#heed.scores.main)([argv])                                     | `heed-feedback scores DIR [--salt-file F] [--all]`: score lines as JSON lines.                                                              |
| [`resolve_salt`](#heed.scores.resolve_salt)([salt])                             | The key for the hashes: `salt`, else `$HEED_SCORES_SALT`; never empty.                                                                      |
| [`score_line`](#heed.scores.score_line)(report, \*, salt)                     | One score line for `report` (see the module).                                                                                               |
| [`score_lines`](#heed.scores.score_lines)(reports, \*[, salt, assistant_only]) | Score lines for `reports`, oldest first.                                                                                                    |
| [`stored_reports`](#heed.scores.stored_reports)(store)                            | The reports in a report store (keys that do not parse are skipped).                                                                         |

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

Whether [`heed.connector`](heed.connector.html.md#module-heed.connector) filed `report` (read from server-set fields).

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
([`heed.connector`](heed.connector.html.md#module-heed.connector)); turn it off to score widget reports too (their `value`
is `None`: a widget report carries no polarity). `salt`: see
[`resolve_salt()`](#heed.scores.resolve_salt).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)]

### heed.scores.stored_reports(store)

The reports in a report store (keys that do not parse are skipped).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`Report`](heed.base.html.md#heed.base.Report)]
