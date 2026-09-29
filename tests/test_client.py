import httpx
import pytest
import respx

from repohealth.sourcecraft.client import AccessDenied, ApiError, RateLimiter, RedisRateLimiter, SourceCraftClient

BASE = "https://api.test"


@respx.mock
def test_paginate_follows_tokens():
    respx.get(f"{BASE}/repos").mock(side_effect=[
        httpx.Response(200, json={"repositories": [{"id": "1"}, {"id": "2"}], "next_page_token": "t2"}),
        httpx.Response(200, json={"repositories": [{"id": "3"}], "next_page_token": ""}),
    ])
    with SourceCraftClient("tok", BASE, rps=1000) as c:
        ids = [r["id"] for r in c.discover_public_repos()]
    assert ids == ["1", "2", "3"]
    assert respx.calls[1].request.url.params["page_token"] == "t2"


@respx.mock
def test_paginate_rejects_repeated_token():
    route = respx.get(f"{BASE}/repos").mock(return_value=httpx.Response(200, json={
        "repositories": [{"id": "one"}], "next_page_token": "same",
    }))
    with SourceCraftClient("tok", BASE, rps=1000) as client, pytest.raises(ApiError) as exc:
        list(client.discover_public_repos())
    assert exc.value.code == "pagination_cycle"
    assert route.call_count == 2


@respx.mock
def test_public_repo_page_returns_cursor():
    respx.get(f"{BASE}/repos").mock(return_value=httpx.Response(200, json={
        "repositories": [{"id": "one"}], "next_page_token": "page-2"}))
    with SourceCraftClient("tok", BASE, rps=1000) as client:
        rows, next_token = client.public_repo_page("page-1")
    assert rows == [{"id": "one"}]
    assert next_token == "page-2"
    assert respx.calls[0].request.url.params["page_token"] == "page-1"


@respx.mock
def test_public_repo_first_page_omits_empty_cursor():
    respx.get(f"{BASE}/repos").mock(return_value=httpx.Response(200, json={"repositories": []}))
    with SourceCraftClient("tok", BASE, rps=1000) as client:
        client.public_repo_page()
    assert "page_token" not in respx.calls[0].request.url.params


@respx.mock
def test_my_repos_paginates_without_pulls_or_issues():
    route = respx.get(f"{BASE}/me/repos").mock(side_effect=[
        httpx.Response(200, json={"repositories": [{"id": "mine"}], "next_page_token": "next"}),
        httpx.Response(200, json={"repositories": [{"id": "shared"}], "next_page_token": ""}),
    ])
    with SourceCraftClient("tok", BASE, rps=1000) as client:
        assert [repo["id"] for repo in client.my_repos()] == ["mine", "shared"]
    assert route.call_count == 2
    assert respx.calls[1].request.url.params["page_token"] == "next"


@respx.mock
def test_retries_on_transport_error_then_succeeds():
    route = respx.get(f"{BASE}/user")
    route.side_effect = [httpx.ConnectError("boom"), httpx.Response(200, json={"username": "u"})]
    with SourceCraftClient("tok", BASE, rps=1000, max_retries=2) as c:
        c._sleep = lambda *a, **k: None
        assert c.user()["username"] == "u"
    assert route.call_count == 2


@respx.mock
def test_403_maps_to_access_denied():
    respx.get(f"{BASE}/repos/o/r/cicd/runs").mock(return_value=httpx.Response(403, json={"error_code": "AccessDenied", "message": "no"}))
    with SourceCraftClient("tok", BASE, rps=1000) as c, pytest.raises(AccessDenied):
        list(c.ci_runs("o", "r"))


@respx.mock
def test_200_with_invalid_json_maps_to_api_error():
    respx.get(f"{BASE}/user").mock(return_value=httpx.Response(200, text="<html>maintenance</html>"))
    with SourceCraftClient("tok", BASE, rps=1000) as c, pytest.raises(ApiError) as exc:
        c.user()
    assert exc.value.status == 200
    assert exc.value.code == "invalid_json"
    assert c.stats.errors == 1


@respx.mock
def test_error_details_list_is_readable():
    respx.get(f"{BASE}/user").mock(return_value=httpx.Response(400, json={"code": "BadRequest", "details": [{"field": "token"}]}))
    with SourceCraftClient("tok", BASE, rps=1000) as c, pytest.raises(ApiError) as exc:
        c.user()
    assert exc.value.status == 400
    assert exc.value.code == "BadRequest"
    assert "token" in exc.value.message


def test_rate_limiter_allows_burst_then_throttles():
    rl = RateLimiter(rps=1000, burst=2)
    rl.acquire()
    rl.acquire()
    assert rl.tokens < 1


def test_distributed_limiter_shares_hashed_key_and_waits(monkeypatch):
    waits = []

    class FakeRedis:
        values = [125, 0]

        def eval(self, script, key_count, key, interval):
            assert "redis.call('TIME')" in script
            assert key_count == 1 and interval == 125
            return self.values.pop(0)

        def close(self):
            pass

    fake = FakeRedis()
    monkeypatch.setattr("redis.Redis.from_url", lambda *_args, **_kwargs: fake)
    monkeypatch.setattr("repohealth.sourcecraft.client.time.sleep", waits.append)
    first = RedisRateLimiter("private-token", 8, "redis://unused")
    second = RedisRateLimiter("private-token", 8, "redis://unused")
    other = RedisRateLimiter("different-token", 8, "redis://unused")
    assert first.key == second.key != other.key
    assert "private-token" not in first.key
    first.acquire()
    assert waits == [0.125]
