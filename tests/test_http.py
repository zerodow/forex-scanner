import io
import json
import urllib.error

import pytest

from screener import datasource
from screener.datasource import DataSourceError, TwelveDataClient, _http_get_json


class FakeResponse:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x.test/api", code, "boom", None, io.BytesIO(body))


class TestHttpGetJson:
    def test_transient_failures_are_retried_then_succeed(self, monkeypatch):
        calls = {"n": 0}

        def fake_urlopen(req, timeout):
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.URLError("connection reset")
            return FakeResponse({"ok": True})

        monkeypatch.setattr(datasource.urllib.request, "urlopen", fake_urlopen)
        monkeypatch.setattr(datasource.time, "sleep", lambda s: None)
        assert _http_get_json("https://x.test/api?apikey=secret") == {"ok": True}
        assert calls["n"] == 3

    def test_gives_up_after_all_retries_without_leaking_query(self, monkeypatch):
        monkeypatch.setattr(
            datasource.urllib.request, "urlopen",
            lambda req, timeout: (_ for _ in ()).throw(urllib.error.URLError("down")),
        )
        monkeypatch.setattr(datasource.time, "sleep", lambda s: None)
        with pytest.raises(DataSourceError, match="after 3 attempts") as exc:
            _http_get_json("https://x.test/api?apikey=secret")
        assert "secret" not in str(exc.value)

    def test_client_error_is_not_retried_and_surfaces_body(self, monkeypatch):
        calls = {"n": 0}

        def fake_urlopen(req, timeout):
            calls["n"] += 1
            raise http_error(401, b'{"message":"Invalid API key"}')

        monkeypatch.setattr(datasource.urllib.request, "urlopen", fake_urlopen)
        with pytest.raises(DataSourceError, match="Invalid API key"):
            _http_get_json("https://x.test/api?apikey=secret")
        assert calls["n"] == 1

    def test_server_error_is_retried(self, monkeypatch):
        calls = {"n": 0}

        def fake_urlopen(req, timeout):
            calls["n"] += 1
            raise http_error(503, b"maintenance")

        monkeypatch.setattr(datasource.urllib.request, "urlopen", fake_urlopen)
        monkeypatch.setattr(datasource.time, "sleep", lambda s: None)
        with pytest.raises(DataSourceError, match="HTTP 503"):
            _http_get_json("https://x.test/api")
        assert calls["n"] == 3


class TestTwelveDataClientPacing:
    def test_missing_api_key_fails_fast(self):
        with pytest.raises(DataSourceError, match="TWELVEDATA_API_KEY"):
            TwelveDataClient(api_key="")

    def test_second_call_sleeps_out_the_interval(self, monkeypatch):
        sleeps: list[float] = []
        clock = {"v": 100.0}
        monkeypatch.setattr(datasource.time, "monotonic", lambda: clock["v"])
        monkeypatch.setattr(datasource.time, "sleep", lambda s: sleeps.append(s))
        client = TwelveDataClient(api_key="k", min_call_interval_s=8.0)
        client._pace()
        assert sleeps == []  # first call goes straight through
        clock["v"] = 103.0   # 3s later
        client._pace()
        assert sleeps == [pytest.approx(5.0)]
