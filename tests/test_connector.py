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


# --- over MCP ---

fastmcp = pytest.importorskip("fastmcp")
py2mcp = pytest.importorskip("py2mcp")


def _server(tool):
    return py2mcp.mk_mcp_server([tool], name="demo")


def test_served_by_py2mcp_the_context_is_hidden_from_the_schema():
    tool = mk_feedback_tool(
        StoreSink({}), server="demo", caller=lambda: None, consent="preview"
    )

    async def go():
        (listed,) = await _server(tool).list_tools()
        return listed

    listed = run(go())
    assert listed.name == "give_feedback"
    assert "ctx" not in listed.parameters["properties"]
    assert {"kind", "summary", "confirm"} <= set(listed.parameters["properties"])


def _call_with(tool, *, elicitation_handler=None, **args):
    from fastmcp import Client

    async def go():
        async with Client(_server(tool), elicitation_handler=elicitation_handler) as c:
            result = await c.call_tool("give_feedback", args)
            return result.data

    return run(go())


@pytest.mark.parametrize(
    "action, status, n", [("accept", "sent", 1), ("decline", "not_sent", 0)]
)
def test_elicit_asks_the_person_through_the_client(action, status, n):
    from fastmcp.client.elicitation import ElicitResult

    seen = []

    async def handler(message, response_type, params, context):
        seen.append(message)
        return ElicitResult(action=action)

    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="elicit", caller=lambda: None
    )
    answer = _call_with(
        tool, elicitation_handler=handler, kind="correction", summary="Wrong page"
    )
    assert answer["status"] == status and len(store) == n
    assert "Wrong page" in seen[0]
    if n:
        assert stored(store)[0].env.extra["consent"] == "elicit"


def test_elicit_without_an_answer_in_time_falls_back_to_a_preview():
    async def slow(message, response_type, params, context):
        await asyncio.sleep(5)

    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", caller=lambda: None, elicit_timeout_s=0.2
    )
    answer = _call_with(tool, elicitation_handler=slow, kind="praise", summary="Good")
    assert answer["status"] == "preview" and store == {}


def test_the_default_consent_is_elicit():
    assert mk_feedback_tool(server="demo").desk.consent == "elicit"


def test_elicit_falls_back_to_a_preview_when_the_client_cannot_ask():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="elicit", caller=lambda: None
    )
    answer = _call_with(tool, kind="correction", summary="Wrong page")
    assert answer["status"] == "preview" and store == {}


# --- scores ---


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
    assert scores_main([str(tmp_path), "--salt", "k"]) == 0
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
        env=Environment(extra={"via": "assistant", "session": "abc-123"}),
    )
    with pytest.raises(ValueError):
        list(score_lines([r]))
    monkeypatch.setenv("HEED_SCORES_SALT", "k")
    (line,) = score_lines([r])
    assert line["session"] and line["session"] != "abc-123"
