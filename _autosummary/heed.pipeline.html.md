# heed.pipeline

The submission pipeline: a [`ReportSubmission`](heed.base.html.md#heed.base.ReportSubmission) becomes a Report.

`process_submission` is the framework-free core every surface shares: the web
endpoint ([`heed.ingest`](heed.ingest.html.md#module-heed.ingest)), the review queue ([`heed.queue`](heed.queue.html.md#module-heed.queue)) and the assistant
tool ([`heed.connector`](heed.connector.html.md#module-heed.connector)). It needs no web framework, so a surface that is not a web
server (an MCP connector, a CLI) can file reports without one.

### Functions

| [`process_submission`](#heed.pipeline.process_submission)(submission, sink, \*[, ...])   | Enrich `submission` into a Report, store any screenshot, and route to `sink`.   |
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
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Report`](heed.base.html.md#heed.base.Report), [`SinkResult`](heed.sinks.base.html.md#heed.sinks.base.SinkResult)]
