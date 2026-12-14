"""The feedback tool served over MCP (py2mcp / FastMCP): schema, elicitation."""

import asyncio

import pytest

from heed.base import Report
from heed.connector import mk_feedback_tool
from heed.sinks.store import StoreSink

fastmcp = pytest.importorskip("fastmcp")
py2mcp = pytest.importorskip("py2mcp")

# fastmcp 4 negotiates protocol 2026-07-28, which has no server-initiated requests.
_MODERN = int(fastmcp.__version__.split(".")[0]) >= 4


def run(coro):
    return asyncio.run(coro)


def stored(store):
    return [Report.model_validate_json(v) for v in store.values()]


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
    "action, value, status, n",
    [
        ("accept", True, "sent", 1),
        ("accept", False, "not_sent", 0),
        ("decline", None, "not_sent", 0),
    ],
)
def test_elicit_asks_the_person_through_the_client(action, value, status, n):
    from fastmcp.client.elicitation import ElicitResult

    seen = []

    async def handler(message, response_type, params, context):
        seen.append(message)
        content = {"value": value} if action == "accept" else None
        return ElicitResult(action=action, content=content)

    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="elicit", caller=lambda: None
    )
    answer = _call_with(
        tool, elicitation_handler=handler, kind="correction", summary="Wrong page"
    )
    if _MODERN:  # no server-initiated requests on 2026-07-28 (heed#109): a preview
        assert answer["status"] == "preview" and store == {} and seen == []
        return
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


def test_elicit_falls_back_to_a_preview_when_the_client_cannot_ask():
    store = {}
    tool = mk_feedback_tool(
        StoreSink(store), server="demo", consent="elicit", caller=lambda: None
    )
    answer = _call_with(tool, kind="correction", summary="Wrong page")
    assert answer["status"] == "preview" and store == {}


# --- scores ---
