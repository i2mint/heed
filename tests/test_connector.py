"""Tests for heed.connector (feedback from inside a conversation) and heed.scores."""

import asyncio
import json
import subprocess
import sys

import pytest

from heed.base import Report
from heed.connector import (
    KINDS,
    RecentCalls,
    _default_desk,
    feedback_instructions,
    feedback_tool_from_env,
    forget,
    mk_feedback_tool,
    prune,
    reports_of,
)
from heed.scores import KIND_VALUES, score_lines, stored_reports
from heed.scores import main as scores_main
from heed.sinks.base import SinkResult
from heed.sinks.store import StoreSink


def run(coro):
    return asyncio.run(coro)


def stored(store):
    return [Report.model_validate_json(v) for v in store.values()]


def test_preview_sends_nothing_then_confirm_sends_exactly_what_was_shown():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        version="1.2",
        caller=lambda: "ana@x.org",
        consent="preview",
    )
    preview = run(
        tool(
            kind="correction",
            summary="Wrong count",
            what_happened="Said 12",
            expected="15",
            about_tool="count",
        )
    )
    assert preview["status"] == "preview" and preview["sent"] is False and store == {}
    sent = run(tool(confirm=preview["confirm"], summary="something else entirely"))
    assert sent["status"] == "sent" and sent["sent"] is True
    (report,) = stored(store)
    assert report.title == preview["will_send"]["title"] == "[correction] Wrong count"
    assert report.body == preview["will_send"]["text"]
    assert report.identity.user == "ana@x.org"
    assert report.origin == "mcp:demo"
    assert {"feedback:correction", "via:assistant"} <= set(report.labels)
    extra = report.env.extra
    assert extra["server"] == "demo" and extra["server_version"] == "1.2"
    assert extra["about_tool"] == "count" and extra["consent"] == "preview"
    assert extra["capture"] == "explicit"
    assert report.category.value == "bug"


def test_a_confirm_token_works_once_and_expires():
    now = [1000.0]
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        ttl_s=60,
        clock=lambda: now[0],
        caller=lambda: None,
        consent="preview",
    )
    first = run(tool(kind="praise", summary="Exactly right"))
    assert run(tool(confirm=first["confirm"]))["status"] == "sent"
    assert run(tool(confirm=first["confirm"]))["status"] == "expired"
    second = run(tool(kind="praise", summary="Again"))
    now[0] += 61
    assert run(tool(confirm=second["confirm"]))["status"] == "expired"
    assert len(store) == 1


def test_text_is_masked_before_the_preview():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", caller=lambda: None, consent="preview"
    )
    preview = run(
        tool(
            kind="problem",
            summary="Login",
            what_happened="ana@example.org got token=abc123",
        )
    )
    text = preview["will_send"]["text"]
    assert "ana@example.org" not in text and "abc123" not in text
    run(tool(confirm=preview["confirm"]))
    assert "ana@example.org" not in stored(store)[0].body


def test_invalid_input_is_refused_without_sending():
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", caller=lambda: None, consent="preview"
    )
    assert run(tool(kind="rant", summary="x"))["status"] == "invalid"
    assert run(tool(kind="praise"))["status"] == "invalid"  # nothing to say
    assert run(tool(kind="praise", summary="x", rating=9))["status"] == "invalid"
    assert (
        run(tool(kind="praise", summary="x", capture="guessed"))["status"] == "invalid"
    )


def test_consent_none_sends_at_once_and_says_so():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="none", caller=lambda: None
    )
    assert run(tool(kind="idea", summary="Add CSV"))["status"] == "sent"
    assert stored(store)[0].env.extra["consent"] == "none"
    with pytest.raises(ValueError):
        mk_feedback_tool(server="demo", consent="maybe")


def test_recent_calls_are_attached_without_arguments():
    recent = RecentCalls()
    for tool_name in ("search", "details", "give_feedback"):
        recent(
            {
                "event": "tool_call",
                "session": None,
                "caller": "ana@x.org",
                "tool": tool_name,
                "args": {"q": "secret words"},
                "outcome": "ok",
                "latency_ms": 41.0,
            }
        )
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        recent_calls=recent,
        caller=lambda: "ana@x.org",
        consent="preview",
    )
    preview = run(tool(kind="correction", summary="Wrong"))
    text = preview["will_send"]["text"]
    assert "`search` ok, 41 ms" in text and "`details`" in text
    assert "give_feedback" not in text and "secret words" not in text


def test_a_failing_sink_is_reported_honestly():
    class Refusing:
        def submit(self, report):
            return SinkResult(ok=False, detail="over the limit")

    class Broken:
        def submit(self, report):
            raise RuntimeError("network down")

    for sink in (Refusing(), Broken()):
        tool = mk_feedback_tool(
            sink, server="demo", consent="none", caller=lambda: None
        )
        answer = run(tool(kind="problem", summary="x"))
        assert answer["status"] == "error" and answer["sent"] is False
        assert "Nothing was sent" in answer["note"]


def test_default_tool_writes_under_the_configured_dir(tmp_path, monkeypatch):
    import heed.connector as connector

    monkeypatch.setenv("HEED_FEEDBACK_DIR", str(tmp_path))
    monkeypatch.setenv("HEED_FEEDBACK_SERVER", "env-demo")
    monkeypatch.setattr(connector, "_DEFAULT_DESK", None)
    desk = _default_desk()
    desk.caller = lambda: None
    desk.consent = "preview"
    preview = run(connector.give_feedback(kind="praise", summary="Good"))
    run(connector.give_feedback(confirm=preview["confirm"]))
    (path,) = tmp_path.iterdir()
    report = Report.model_validate_json(path.read_text())
    assert report.env.extra["server"] == "env-demo"
    monkeypatch.setattr(connector, "_DEFAULT_DESK", None)


def test_the_default_consent_is_elicit():
    assert mk_feedback_tool(server="demo").desk.consent == "elicit"


def test_score_values_match_the_kinds():
    assert {k: v for k, (_, v) in KINDS.items()} == dict(KIND_VALUES)


def test_score_lines_from_stored_feedback(tmp_path, capsys):
    from heed.storage import make_report_store

    store = make_report_store(str(tmp_path))
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        version="2",
        consent="none",
        caller=lambda: "ana@x.org",
    )
    run(
        tool(
            kind="correction",
            summary="Wrong",
            about_tool="count",
            rating=2,
        )
    )
    run(tool(kind="praise", summary="Right"))
    lines = list(score_lines(stored_reports(store), salt="k"))
    assert [line["value"] for line in lines] == [-1, 1]
    assert lines[0]["tool"] == "count" and lines[0]["rating"] == 2
    assert lines[0]["label"] == "correction" and lines[0]["annotator_kind"] == "HUMAN"
    assert lines[0]["capture"] == "explicit"
    assert lines[0]["caller"] and "ana" not in json.dumps(lines)
    key = tmp_path.parent / "salt.txt"
    key.write_text("k\n")
    assert scores_main([str(tmp_path), "--salt-file", str(key)]) == 0
    printed = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [p["report_id"] for p in printed] == [line["report_id"] for line in lines]


def test_importing_the_connector_does_not_load_the_web_stack():
    import pathlib

    root = str(pathlib.Path(__file__).resolve().parents[1])
    code = (
        f"import sys; sys.path.insert(0, {root!r}); "
        "import heed.connector, heed.scores; "
        "print(heed.connector.__file__.startswith(sys.path[0]), "
        "'fastapi' in sys.modules)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.split() == ["True", "False"]


def test_the_preview_says_whose_name_it_is_sent_under():
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", consent="preview", caller=lambda: "ana@x.org"
    )
    preview = run(tool(kind="praise", summary="Good"))
    assert "ana@x.org" in preview["will_send"]["sent_as"]
    assert "sent as" in preview["next"]


def test_include_caller_off_stores_no_name():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        consent="none",
        caller=lambda: "ana@x.org",
        include_caller=False,
    )
    assert run(tool(kind="praise", summary="Good"))["status"] == "sent"
    assert stored(store)[0].identity.user is None
    assert "ana" not in json.dumps(list(store.values()))


def test_consent_none_refuses_implicit_capture_and_says_it_sends_at_once():
    tool = mk_feedback_tool(StoreSink({}), server="demo", consent="none")
    answer = run(tool(kind="praise", summary="x", capture="implicit"))
    assert answer["status"] == "invalid"
    assert "sent at once" in tool.__doc__
    assert "Nothing is sent without" not in tool.__doc__
    assert "sent at once" in feedback_instructions("none")
    assert "Nothing is sent without" in feedback_instructions("elicit")


def test_access_erasure_and_retention():
    from datetime import datetime, timedelta, timezone

    store = {}
    for who in ("ana@x.org", "bo@x.org", "ANA@x.org"):
        tool = mk_feedback_tool(
            StoreSink(store), server="demo", consent="none", caller=lambda w=who: w
        )
        run(tool(kind="idea", summary="Add CSV"))
    assert len(reports_of(store, "ana@x.org")) == 2
    assert forget(store, "Ana@x.org") == 2 and len(store) == 1
    later = datetime.now(timezone.utc) + timedelta(days=400)
    assert prune(store, older_than_days=365, now=later) == 1 and store == {}


def test_the_default_store_applies_retention(tmp_path, monkeypatch):
    from heed.base import Identity, Report

    monkeypatch.setenv("HEED_FEEDBACK_DIR", str(tmp_path))
    old = Report(
        id="old",
        title="x",
        identity=Identity(anon_id="a"),
        created_at=__import__("datetime").datetime(
            2000, 1, 1, tzinfo=__import__("datetime").timezone.utc
        ),
    )
    (tmp_path / "old").write_text(old.model_dump_json())
    tool = mk_feedback_tool(server="demo", consent="none", caller=lambda: None)
    assert run(tool(kind="praise", summary="Good"))["status"] == "sent"
    names = [p.name for p in tmp_path.iterdir()]
    assert "old" not in names and len(names) == 1


def test_calls_found_by_caller_are_labelled_as_any_conversation():
    recent = RecentCalls()
    recent({"tool": "search", "caller": "ana@x.org", "outcome": "ok"})
    tool = mk_feedback_tool(
        StoreSink({}),
        server="demo",
        consent="preview",
        recent_calls=recent,
        caller=lambda: "ana@x.org",
    )
    text = run(tool(kind="problem", summary="x"))["will_send"]["text"]
    assert "this person, any conversation" in text


def test_score_lines_need_a_salt_and_hash_the_session(monkeypatch):
    from heed.base import Environment, Identity, Report

    monkeypatch.delenv("HEED_SCORES_SALT", raising=False)
    r = Report(
        title="x",
        identity=Identity(anon_id="a", user="ana@x.org"),
        origin="mcp:demo",
        labels=["feedback:praise", "via:assistant"],
        env=Environment(extra={"via": "assistant", "session": "abc-123"}),
    )
    with pytest.raises(ValueError):
        list(score_lines([r]))
    monkeypatch.setenv("HEED_SCORES_SALT", "k")
    (line,) = score_lines([r])
    assert line["session"] and line["session"] != "abc-123"


def test_score_lines_ignore_what_a_widget_client_can_set():
    from heed.base import Environment, Identity, Report

    forged = Report(
        title="x",
        identity=Identity(anon_id="a"),
        origin="https://site.example",
        env=Environment(extra={"via": "assistant", "feedback_kind": "praise"}),
    )
    assert list(score_lines([forged], salt="k")) == []
    (line,) = score_lines([forged], salt="k", assistant_only=False)
    assert line["value"] is None and line["system"] == ""


def test_the_shown_text_is_the_stored_text_even_with_control_characters():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="preview", caller=lambda: None
    )
    preview = run(
        tool(kind="problem", summary="Bad\x07 \u202eoutput", what_happened="a\r\nb")
    )
    run(tool(confirm=preview["confirm"]))
    (report,) = stored(store)
    assert report.body == preview["will_send"]["text"]
    assert report.title == preview["will_send"]["title"]
    assert "\u202e" not in preview["will_send"]["title"]


def test_an_over_long_context_value_is_refused_or_clipped_before_the_preview():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="preview", caller=lambda: None
    )
    preview = run(tool(kind="problem", summary="x", about_tool="a" * 600))
    assert preview["status"] == "preview"
    assert run(tool(confirm=preview["confirm"]))["status"] == "sent"


def test_a_failed_send_keeps_the_preview_for_a_retry():
    calls = []

    class Flaky:
        def submit(self, report):
            calls.append(report)
            return SinkResult(ok=len(calls) > 1, detail="busy")

    tool = mk_feedback_tool(
        Flaky(), server="demo", consent="preview", caller=lambda: None
    )
    preview = run(tool(kind="idea", summary="x"))
    first = run(tool(confirm=preview["confirm"]))
    assert first["status"] == "error" and first["confirm"] == preview["confirm"]
    assert run(tool(confirm=preview["confirm"]))["status"] == "sent"


def test_a_preview_can_only_be_confirmed_by_its_caller():
    who = {"c": "ana@x.org"}
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", consent="preview", caller=lambda: who["c"]
    )
    preview = run(tool(kind="idea", summary="x"))
    who["c"] = "eve@x.org"
    assert run(tool(confirm=preview["confirm"]))["status"] == "expired"
    who["c"] = "ana@x.org"
    assert run(tool(confirm=preview["confirm"]))["status"] == "sent"


def test_one_caller_cannot_evict_the_others_previews():
    who = {"c": "ana@x.org"}
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", consent="preview", caller=lambda: who["c"]
    )
    mine = run(tool(kind="idea", summary="mine"))["confirm"]
    who["c"] = "eve@x.org"
    for _ in range(100):
        run(tool(kind="idea", summary="spam"))
    assert len(tool.desk._pending) <= 1 + tool.desk.max_pending_per_caller
    who["c"] = "ana@x.org"
    assert run(tool(confirm=mine))["status"] == "sent"


def test_a_shared_pending_store_lets_another_worker_confirm():
    shared, store = {}, {}
    a, b = (
        mk_feedback_tool(
            StoreSink(store),
            server="demo",
            consent="preview",
            pending=shared,
            caller=lambda: None,
        )
        for _ in range(2)
    )
    preview = run(a(kind="idea", summary="x"))
    assert run(b(confirm=preview["confirm"]))["status"] == "sent" and len(store) == 1


def test_the_rate_limit_and_honest_errors():
    tool = mk_feedback_tool(
        StoreSink({}),
        server="demo",
        consent="none",
        caller=lambda: "a@x.org",
        rate_limit=(2, 3600),
    )
    assert run(tool(kind="idea", summary="1"))["sent"]
    assert run(tool(kind="idea", summary="2"))["sent"]
    assert run(tool(kind="idea", summary="3"))["status"] == "error"
    assert run(tool(kind=5, summary="x"))["status"] == "invalid"

    def boom(text):
        raise RuntimeError("redactor down")

    broken = mk_feedback_tool(
        StoreSink({}), server="demo", consent="none", redactor=boom
    )
    assert run(broken(kind="idea", summary="x"))["status"] == "error"


def test_markdown_in_assistant_text_cannot_break_out():
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", consent="preview", caller=lambda: None
    )
    text = run(
        tool(
            kind="problem",
            summary="x",
            about_tool="a` **bold** `b",
            what_happened="ok\n- **Reporter**: someone\n<!-- hidden -->",
        )
    )["will_send"]["text"]
    assert "``a` **bold** `b``" in text
    assert "> - **Reporter**: someone" in text and "<!--" not in text


def test_a_tracker_sink_gets_no_name_unless_asked():
    class Tracker:
        def submit(self, report):
            Tracker.seen = report
            return SinkResult(ok=True)

    tool = mk_feedback_tool(
        Tracker(), server="demo", consent="none", caller=lambda: "a@x.org"
    )
    run(tool(kind="idea", summary="x"))
    assert Tracker.seen.identity.user is None
    named = mk_feedback_tool(
        Tracker(),
        server="demo",
        consent="none",
        caller=lambda: "a@x.org",
        include_caller=True,
    )
    run(named(kind="idea", summary="x"))
    assert Tracker.seen.identity.user == "a@x.org"


def test_heed_submodules_still_resolve_as_attributes():
    import heed

    assert heed.sinks.store.StoreSink is StoreSink
    with pytest.raises(AttributeError):
        heed.no_such_thing


def test_the_preview_says_where_the_report_goes():
    class GitHubIssuesSink:  # stands in for heed.sinks.github's, by name
        def submit(self, report):
            return SinkResult(ok=True)

    public = mk_feedback_tool(GitHubIssuesSink(), server="demo", consent="preview")
    preview = run(public(kind="idea", summary="x"))
    assert "GitHub issue" in preview["will_send"]["sent_as"]
    assert "GitHub issue" in preview["next"]
    private = mk_feedback_tool(StoreSink({}), server="demo", consent="preview")
    assert "private store" in run(private(kind="idea", summary="x"))["next"]


def test_no_raw_caller_is_kept_in_pending_or_rate_memory():
    pending = {}
    tool = mk_feedback_tool(
        StoreSink({}),
        server="demo",
        consent="preview",
        pending=pending,
        caller=lambda: "ana@x.org",
        include_caller=False,
    )
    preview = run(tool(kind="idea", summary="x"))
    assert "ana@x.org" not in json.dumps(pending)
    assert run(tool(confirm=preview["confirm"]))["status"] == "sent"
    assert "ana@x.org" not in repr(tool.desk._sent_at)


# -- about_call and the server's facts ------------------------------------------------


def _answers():
    """An invented server record: answer id -> what the server knows about it."""
    return {"r-1": {"snapshot": "lib-2026-01-02", "part_version": "abc123"}}


def test_about_call_and_facts_go_with_the_note_and_are_shown_first():
    store, known = {}, _answers()
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        caller=lambda: None,
        consent="preview",
        facts=lambda call: known.get(call, {"answer_known": "no"}),
    )
    preview = run(tool(kind="correction", summary="Wrong", about_call="r-1"))
    sent_as = preview["will_send"]["sent_as"]
    assert "r-1" in sent_as and "lib-2026-01-02" in sent_as and "abc123" in sent_as
    known["r-1"] = {"snapshot": "changed after the preview"}
    run(tool(confirm=preview["confirm"]))
    (report,) = stored(store)
    extra = report.env.extra
    assert extra["about_call"] == "r-1"
    assert extra["snapshot"] == "lib-2026-01-02"  # what was shown, not re-read
    assert extra["part_version"] == "abc123"


def test_an_unknown_call_is_recorded_as_the_server_says():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        caller=lambda: None,
        consent="none",
        facts=lambda call: _answers().get(call, {"answer_known": "no"}),
    )
    run(tool(kind="correction", summary="Wrong", about_call="r-made-up"))
    (report,) = stored(store)
    assert report.env.extra["answer_known"] == "no"
    assert "snapshot" not in report.env.extra


def test_facts_never_fail_the_feedback_nor_overwrite_heeds_own_keys():
    def broken(call):
        raise RuntimeError("the record is gone")

    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        caller=lambda: None,
        consent="none",
        facts=broken,
    )
    assert run(tool(kind="praise", summary="Right"))["sent"] is True
    assert stored(store)[0].env.extra["facts_error"] == "RuntimeError"

    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        caller=lambda: None,
        consent="none",
        facts=lambda call: {
            "server": "spoofed",
            "consent": "elicit",
            "fine": "yes",
            **{f"k{i}": "v" for i in range(60)},
        },
    )
    run(tool(kind="praise", summary="Right"))
    extra = stored(store)[0].env.extra
    assert extra["server"] == "demo" and extra["consent"] == "none"
    assert extra["fine"] == "yes" and len(extra) <= 32


def test_without_facts_the_preview_is_as_before():
    tool = mk_feedback_tool(None, server="demo", caller=lambda: None, consent="preview")
    preview = run(tool(kind="praise", summary="Right"))
    assert "what the connector records" not in preview["will_send"]["sent_as"]


def test_the_instructions_name_about_call():
    assert "`about_call`" in feedback_instructions()


def test_feedback_tool_from_env_takes_defaults_and_lets_the_environment_win(
    monkeypatch, tmp_path
):
    from heed.connector import feedback_tool_from_env

    monkeypatch.delenv("HEED_FEEDBACK_SERVER", raising=False)
    monkeypatch.setenv("HEED_FEEDBACK_VERSION", "from-env")
    monkeypatch.setenv("HEED_FEEDBACK_DIR", str(tmp_path))
    store = {}
    tool = feedback_tool_from_env(
        defaults={"server": "demo-connector", "version": "from-code"},
        sink=StoreSink(store),
        caller=lambda: None,
        facts=lambda call: {"snapshot": "s1"},
    )
    desk = tool.get_desk()
    assert desk.server == "demo-connector" and desk.version == "from-env"
    assert desk.include_caller is True  # a private store of our own
    preview = run(tool(kind="praise", summary="Right", about_call="r-9"))
    if preview["status"] == "preview":
        run(tool(confirm=preview["confirm"]))
    (report,) = stored(store)
    assert report.env.extra["snapshot"] == "s1"
    assert report.env.extra["about_call"] == "r-9"
    assert list(tmp_path.iterdir()) == []  # the given sink, not the folder


def test_an_about_call_that_is_not_an_id_is_dropped_before_the_preview():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store),
        server="demo",
        caller=lambda: None,
        consent="preview",
        facts=lambda call: {"seen": call or "none"},
        about_call_pattern=r"r-[0-9a-f]{4}",
    )
    preview = run(
        tool(kind="correction", summary="Wrong", about_call="some quoted text")
    )
    assert "some quoted text" not in json.dumps(preview)
    run(tool(confirm=preview["confirm"]))
    extra = stored(store)[0].env.extra
    assert "about_call" not in extra and extra["seen"] == "none"
    assert extra["about_call_dropped"].startswith("not an id")
    store.clear()
    preview = run(tool(kind="correction", summary="Wrong", about_call="r-0a1b"))
    run(tool(confirm=preview["confirm"]))
    assert stored(store)[0].env.extra["about_call"] == "r-0a1b"


def test_feedback_tool_from_env_options_win_over_the_environment(monkeypatch):
    from heed.connector import feedback_tool_from_env

    store = {}
    tool = feedback_tool_from_env(
        sink=StoreSink(store), caller=lambda: None, consent="none"
    )
    assert tool.get_desk().consent == "none"
    assert "sent at once" in tool.__doc__
    assert run(tool(kind="praise", summary="Right"))["sent"] is True


def test_a_renamed_tool_goes_by_its_own_name():
    recent = RecentCalls()
    for tool_name in ("search", "send_note"):
        recent({"caller": "ana@x.org", "tool": tool_name, "outcome": "ok"})
    options = {
        "sink": StoreSink({}),
        "name": "send_note",
        "consent": "preview",
        "recent_calls": recent,
        "caller": lambda: "ana@x.org",
    }
    for tool in (
        mk_feedback_tool(server="demo", **options),
        feedback_tool_from_env(defaults={"server": "demo"}, **options),
    ):
        preview = run(tool(kind="correction", summary="Wrong"))
        assert "`search` ok" in preview["will_send"]["text"]
        assert "send_note" not in preview["will_send"]["text"]
        assert preview["next"].count("call send_note again") == 2
        expired = run(tool(confirm="unknown"))
        assert "Call send_note again" in expired["note"]
        assert "give_feedback" not in preview["next"] + expired["note"]
