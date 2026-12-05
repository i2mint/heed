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
