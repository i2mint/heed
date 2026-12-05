"""GitHubIssuesSink keeps itself under GitHub's content-creation limits (#105)."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from heed import GitHubIssuesSink, HeedConfig, Identity, Report
from heed.ingest import make_router


class _Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def _sink(clock, **kw):
    made = []

    def create(*, title, body, labels):
        made.append(title)
        return {"number": len(made), "html_url": f"u/{len(made)}"}

    return GitHubIssuesSink(create, clock=clock, **kw), made


def _report(title="t"):
    return Report(title=title, identity=Identity(anon_id="anon12345"))


def test_over_the_minute_limit_nothing_is_created_and_a_retry_time_is_given():
    clock = _Clock()
    sink, made = _sink(clock, max_creates_per_minute=2, max_creates_per_hour=None)
    assert [sink.submit(_report()).ok for _ in range(2)] == [True, True]
    refused = sink.submit(_report())
    assert not refused.ok and len(made) == 2
    assert 1 <= refused.retry_after <= 60
    clock.now += 61  # the window moved on
    assert sink.submit(_report()).ok and len(made) == 3


def test_the_hour_limit_holds_even_when_the_minute_limit_does_not():
    clock = _Clock()
    sink, made = _sink(clock, max_creates_per_minute=100, max_creates_per_hour=3)
    results = []
    for _ in range(5):
        results.append(sink.submit(_report()))
        clock.now += 30
    assert [r.ok for r in results] == [True, True, True, False, False]
    assert results[-1].retry_after > 60


def test_limits_can_be_switched_off():
    sink, made = _sink(_Clock(), max_creates_per_minute=None, max_creates_per_hour=None)
    assert all(sink.submit(_report()).ok for _ in range(500))


def test_the_endpoint_answers_a_throttled_report_with_a_retryable_503():
    sink, made = _sink(_Clock(), max_creates_per_minute=1, max_creates_per_hour=None)
    app = FastAPI()
    app.include_router(make_router(sink, config=HeedConfig()))
    client = TestClient(app)
    post = lambda: client.post(  # noqa: E731
        "/report", data={"title": "x"}, headers={"origin": "http://test"}
    )
    assert post().status_code == 200
    again = post()
    assert again.status_code == 503
    assert int(again.headers["Retry-After"]) >= 1
    assert len(made) == 1


def test_a_refusal_by_the_hour_window_does_not_eat_the_minute_budget():
    clock = _Clock()
    sink, made = _sink(clock, max_creates_per_minute=2, max_creates_per_hour=2)
    assert [sink.submit(_report()).ok for _ in range(2)] == [True, True]
    for _ in range(5):  # refused by both: nothing is taken
        assert not sink.submit(_report()).ok
    clock.now += 61  # minute window free again, hour window still full
    assert not sink.submit(_report()).ok
    clock.now += 3600
    assert sink.submit(_report()).ok and sink.submit(_report()).ok


def test_sinks_can_share_one_budget():
    from heed.sinks.github import CreateThrottle

    clock = _Clock()
    shared = CreateThrottle([(1, 60.0)], clock=clock)
    first, _ = _sink(clock, throttle=shared)
    second, _ = _sink(clock, throttle=shared)
    assert first.submit(_report()).ok and not second.submit(_report()).ok


def test_githubs_own_rate_limit_refusal_becomes_a_retryable_failure():
    class Refused(Exception):
        status = 403
        headers = {"retry-after": "30"}

    def create(**kw):
        raise Refused()

    res = GitHubIssuesSink(create).submit(_report())
    assert not res.ok and res.retry_after == 30


def test_other_errors_still_raise():
    import pytest

    def create(**kw):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        GitHubIssuesSink(create).submit(_report())
