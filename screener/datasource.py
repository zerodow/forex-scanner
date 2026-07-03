"""OHLC data clients: TwelveData (primary — FX pairs + gold spot) and
Yahoo Finance chart API (DXY only, no affordable official source exists).

Parsing is split into pure functions that take an explicit `now` so tests can
pin completeness logic without the network.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from .models import Candle


class DataSourceError(RuntimeError):
    """Raised when a provider returns an error or unusable payload."""


INTERVAL_DELTAS = {
    "1day": timedelta(days=1),
    "1d": timedelta(days=1),
    "4h": timedelta(hours=4),
    "1h": timedelta(hours=1),
    "60m": timedelta(hours=1),
}


def _read_error_body(err: urllib.error.HTTPError) -> str:
    try:
        return err.read().decode()[:300] or str(err.reason)
    except OSError:
        return str(err.reason)


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 30, retries: int = 3) -> dict:
    endpoint = url.split("?")[0]  # never include the query string (api key) in errors
    last_err: object = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            detail = _read_error_body(err)
            if 400 <= err.code < 500:  # client error — retrying cannot help
                raise DataSourceError(f"GET {endpoint} -> HTTP {err.code}: {detail}") from err
            last_err = f"HTTP {err.code}: {detail}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            last_err = err
        if attempt < retries - 1:
            time.sleep(2.0 * (attempt + 1))
    raise DataSourceError(f"GET {endpoint} failed after {retries} attempts: {last_err}")


def parse_twelvedata(payload: dict, interval: str, now: datetime) -> list[Candle]:
    if payload.get("status") == "error" or "values" not in payload:
        raise DataSourceError(f"TwelveData error: {payload.get('message', payload)}")
    delta = INTERVAL_DELTAS[interval]
    candles = []
    for row in payload["values"]:
        try:
            raw = row["datetime"]
            fmt = "%Y-%m-%d %H:%M:%S" if " " in raw else "%Y-%m-%d"
            bar_time = datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
            candle = Candle(
                time=bar_time,
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                complete=bar_time + delta <= now,
            )
        except (KeyError, TypeError, ValueError) as err:
            raise DataSourceError(f"TwelveData returned a malformed row {row!r}: {err}") from err
        candles.append(candle)
    candles.sort(key=lambda c: c.time)
    return candles


def parse_yahoo(payload: dict, interval: str, now: datetime) -> list[Candle]:
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise DataSourceError(f"Yahoo error: {chart['error']}")
    results = chart.get("result") or []
    if not results:
        raise DataSourceError("Yahoo returned an empty result")
    result = results[0]
    try:
        timestamps = result.get("timestamp") or []
        quote = result["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError) as err:
        raise DataSourceError(f"Yahoo payload is missing quote data: {err}") from err
    delta = INTERVAL_DELTAS[interval]
    candles = []
    for i, ts in enumerate(timestamps):
        try:
            o, h, l, c = quote["open"][i], quote["high"][i], quote["low"][i], quote["close"][i]
        except (KeyError, IndexError, TypeError) as err:
            raise DataSourceError(f"Yahoo quote arrays are shorter than timestamps (index {i})") from err
        if None in (o, h, l, c):
            continue  # Yahoo pads illiquid slots with nulls
        bar_time = datetime.fromtimestamp(ts, tz=timezone.utc)
        candles.append(
            Candle(time=bar_time, open=o, high=h, low=l, close=c, complete=bar_time + delta <= now)
        )
    return candles


class TwelveDataClient:
    """time_series client with built-in pacing for the 8-credits/min free tier."""

    BASE = "https://api.twelvedata.com/time_series"

    def __init__(self, api_key: str, min_call_interval_s: float = 8.0):
        if not api_key:
            raise DataSourceError("TWELVEDATA_API_KEY is missing — add it to .env")
        self._key = api_key
        self._min_interval = min_call_interval_s
        self._last_call: float | None = None

    def fetch(self, symbol: str, interval: str, outputsize: int) -> list[Candle]:
        self._pace()
        query = urllib.parse.urlencode(
            {
                "symbol": symbol,
                "interval": interval,
                "outputsize": outputsize,
                # Hardwired: parsing stamps bars as UTC, and completeness math
                # compares against UTC now. A configurable timezone here would
                # silently mislabel bar times and corrupt forming-bar detection.
                "timezone": "UTC",
                "apikey": self._key,
            }
        )
        payload = _http_get_json(f"{self.BASE}?{query}")
        return parse_twelvedata(payload, interval, now=datetime.now(timezone.utc))

    def _pace(self) -> None:
        if self._last_call is not None:
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
        self._last_call = time.monotonic()


class YahooClient:
    BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"
    HEADERS = {"User-Agent": "Mozilla/5.0"}

    def fetch(self, symbol: str, interval: str, range_: str) -> list[Candle]:
        query = urllib.parse.urlencode({"interval": interval, "range": range_})
        url = f"{self.BASE}{urllib.parse.quote(symbol)}?{query}"
        payload = _http_get_json(url, headers=self.HEADERS)
        return parse_yahoo(payload, interval, now=datetime.now(timezone.utc))
