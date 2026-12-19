"""Rabbinic detection and the Sefaria client, with HTTP mocked."""

import io
import json
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

from scripture_verify.cache import ResultCache
from scripture_verify.sefaria import (
    BODY_LIMIT,
    NetworkError,
    SefariaClient,
    SefariaRedirectHandler,
    _default_fetch,
    _read_bounded,
    build_sefaria_opener,
    check_sefaria,
    detect_rabbinic,
    ref_to_path,
    refs_equal,
)


def _hit(text: str, fragment: str):
    matches = [hit for hit in detect_rabbinic(text) if fragment in hit.raw]
    assert matches, f"no hit containing {fragment!r} in {text!r}"
    return matches[0]


def test_required_citations_canonicalize():
    cases = {
        "Chullin 91a": ("Chullin 91a", None),
        "Bava Batra 10a": ("Bava Batra 10a", None),
        "Taanit 9a": ("Taanit 9a", None),
        "Yerushalmi Shekalim 1:4": ("Jerusalem Talmud Shekalim 1:4", None),
        "Vayikra Rabbah 34:8": ("Vayikra Rabbah 34:8", None),
        "Bereishit Rabbah 1:1": ("Bereshit Rabbah 1:1", None),
        "Gen. Rabbah 1:1": ("Bereshit Rabbah 1:1", None),
        "Rashi on Genesis 1:1": ("Rashi on Genesis 1:1", None),
        "Ibn Ezra on Exodus 20:8": ("Ibn Ezra on Exodus 20:8", None),
        "Radak on Psalms 23:1": ("Radak on Psalms 23:1", None),
        "Ramban on Genesis 1:1": ("Ramban on Genesis 1:1", None),
        "Targum Onkelos Genesis 1:1": ("Onkelos Genesis 1:1", None),
        "Onkelos on Genesis 1:1": ("Onkelos Genesis 1:1", None),
        "b. Hullin 91a": ("Chullin 91a", None),
        "Chullin 999a": ("Chullin 999a", "outside"),
        "Chullin 91z": ("Chullin 91z", "amud"),
        "Vayikra Rabbah 99:1": ("Vayikra Rabbah 99:1", "outside"),
        "BT NotATractate 12a": ("BT NotATractate 12a", "Unrecognized"),
        "NotATractate 12a": ("NotATractate 12a", "Unrecognized"),
        "Foo Rabbah 1:1": ("Foo Rabbah 1:1", "Unrecognized"),
    }
    for raw, (query, error_bit) in cases.items():
        hit = _hit(raw, raw.split()[0] if raw.startswith("BT") else raw[:4])
        assert hit.query == query
        if error_bit is None:
            assert hit.local_error is None
        else:
            assert hit.local_error and error_bit in hit.local_error


def test_figure_and_plain_prose_are_ignored():
    assert detect_rabbinic("Figure 1a. Rashi on the plain sense of the verse.") == []


def test_code_is_not_a_citation():
    assert detect_rabbinic("See `Chullin 999a` and\n\n```\nNotATractate 12a\n```\n") == []


def test_ref_path_and_equality():
    assert ref_to_path("Bava Batra 10a") == "Bava_Batra.10a"
    assert ref_to_path("Rashi on Genesis 1:1") == "Rashi_on_Genesis.1.1"
    assert refs_equal("Chullin 91a", "Chullin.91a")
    assert not refs_equal("Chullin 91a", "Chullin 2a")


def _client(fetch, cache: ResultCache, sleeps: list[float], interval: float = 0.4) -> SefariaClient:
    clock = {"now": 1000.0}

    def monotonic() -> float:
        return clock["now"]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    return SefariaClient(
        cache=cache,
        min_interval=interval,
        fetch=fetch,
        sleep=sleep,
        monotonic=monotonic,
    )


def test_lookup_uses_name_api_then_english_text(tmp_path: Path):
    calls: list[str] = []

    def fetch(url: str) -> dict:
        calls.append(url)
        if "/api/name/" in url:
            return {"is_ref": True, "ref": "Chullin 91a"}
        if "/api/v3/" in url:
            return {
                "ref": "Chullin 91a",
                "versions": [{"language": "en", "text": ["<b>Rav Ashi said:</b> the fat is permitted."]}],
            }
        raise AssertionError(url)

    sleeps: list[float] = []
    cache = ResultCache(tmp_path / "cache.json")
    client = _client(fetch, cache, sleeps)
    first = client.lookup("Chullin 91a")
    second = client.lookup("Chullin 91a")
    assert first.status == "verified"
    assert first.canonical == "Chullin 91a"
    assert first.url == "https://www.sefaria.org/Chullin.91a"
    assert first.snippet.startswith("Rav Ashi said:")
    assert "<b>" not in (first.snippet or "")
    assert first.cached is False
    assert second.cached is True
    assert second.status == "verified"
    assert calls == [
        "https://www.sefaria.org/api/name/Chullin%2091a",
        "https://www.sefaria.org/api/v3/texts/Chullin.91a?version=english",
    ]
    assert sleeps and sleeps[0] <= 0.4
    cache.save()
    assert (tmp_path / "cache.json").exists()


def test_text_api_clamp_is_not_a_hit(tmp_path: Path):
    def fetch(url: str) -> dict:
        if "/api/name/" in url:
            return {"is_ref": True, "ref": "Chullin 999a"}
        return {"ref": "Chullin 2a", "versions": [{"language": "en", "text": ["clamped"]}]}

    client = _client(fetch, ResultCache(tmp_path / "cache.json"), [])
    result = client.lookup("Chullin 999a")
    assert result.status == "not_found"
    assert "instead" in result.message


def test_name_api_rejection_and_error_field(tmp_path: Path):
    def fetch(url: str) -> dict:
        if "NotATractate" in url:
            return {"is_ref": False}
        return {"error": "no such ref", "ref": "Missing 1"}

    client = _client(fetch, ResultCache(None, enabled=False), [], interval=0)
    missing = client.lookup("NotATractate 5a")
    assert missing.status == "not_found"
    errored = client.lookup("Missing 1")
    assert errored.status == "not_found"


def test_http_5xx_is_unavailable_and_not_cached(tmp_path: Path):
    calls = {"count": 0}

    def fetch(url: str) -> dict:
        calls["count"] += 1
        return {"error": "unavailable", "_status": 503}

    cache = ResultCache(tmp_path / "cache.json")
    client = _client(fetch, cache, [], interval=0)
    first = client.lookup("Chullin 91a")
    second = client.lookup("Chullin 91a")
    assert first.status == "unavailable"
    assert second.status == "unavailable"
    assert second.cached is False
    assert cache.entries == {}
    assert calls["count"] >= 2


def test_network_failure_is_unverified_and_not_cached(tmp_path: Path):
    def fetch(url: str) -> dict:
        raise NetworkError("down")

    cache = ResultCache(tmp_path / "cache.json")
    client = _client(fetch, cache, [], interval=0)
    result = client.lookup("Chullin 91a")
    assert result.status == "unavailable"
    assert cache.entries == {}


def test_offline_uses_cache_and_misses_warn(tmp_path: Path):
    cache = ResultCache(tmp_path / "cache.json")
    cache.put(
        "chullin 91a",
        {
            "query": "Chullin 91a",
            "status": "verified",
            "canonical": "Chullin 91a",
            "url": "https://www.sefaria.org/Chullin.91a",
            "snippet": "Rav Ashi said",
            "message": "verified",
            "language": "en",
        },
    )

    def fetch(url: str) -> dict:
        raise AssertionError("offline client must not fetch")

    client = SefariaClient(cache=cache, offline=True, fetch=fetch)
    hit = client.lookup("Chullin 91a")
    miss = client.lookup("Bava Batra 10a")
    assert hit.status == "verified" and hit.cached
    assert miss.status == "unavailable"
    findings = check_sefaria("Chullin 91a. Bava Batra 10a.", "study.md", client)
    assert [finding.severity for finding in findings] == ["info", "warning"]


def test_v2_fallback_snippet(tmp_path: Path):
    def fetch(url: str) -> dict:
        if "/api/name/" in url:
            return {"is_ref": True, "ref": "Bava Batra 10a"}
        if "/api/v3/" in url:
            raise NetworkError("v3 down")
        return {"ref": "Bava Batra 10a", "text": ["<i>Rabbi</i> said: charity."]}

    client = _client(fetch, ResultCache(tmp_path / "cache.json"), [], interval=0)
    result = client.lookup("Bava Batra 10a")
    assert result.status == "verified"
    assert result.snippet == "Rabbi said: charity."


def test_definitive_404_is_cached_and_transient_statuses_are_not(tmp_path: Path):
    def run(status: int):
        calls = {"count": 0}

        def fetch(url: str) -> dict:
            calls["count"] += 1
            return {"error": "from sefaria", "_status": status}

        cache = ResultCache(tmp_path / f"cache-{status}.json")
        client = _client(fetch, cache, [], interval=0)
        first = client.lookup("Chullin 91a")
        second = client.lookup("Chullin 91a")
        return first, second, calls["count"], cache

    found, again, calls, cache = run(404)
    assert found.status == "not_found"
    assert again.cached is True
    assert calls == 1
    assert cache.entries

    for status in (408, 429, 503):
        first, second, calls, cache = run(status)
        assert first.status == "unavailable"
        assert second.status == "unavailable"
        assert second.cached is False
        assert calls >= 2
        assert cache.entries == {}


def test_oversized_body_is_rejected():
    class Response:
        def read(self, amount: int = -1) -> bytes:
            assert amount == BODY_LIMIT + 1
            return b"x" * amount

    try:
        _read_bounded(Response())
    except NetworkError as exc:
        assert "2 MiB" in str(exc)
    else:
        raise AssertionError("oversized body was accepted")


def test_slow_body_hits_the_read_deadline():
    class Response:
        def read(self, amount: int = -1) -> bytes:
            return b"{}"

    times = iter((0.0, 11.0))

    def monotonic() -> float:
        return next(times)

    try:
        _read_bounded(Response(), monotonic=monotonic)
    except NetworkError as exc:
        assert "deadline" in str(exc)
    else:
        raise AssertionError("slow body was accepted")


def test_disallowed_redirect_and_tls_floor():
    handler = SefariaRedirectHandler()
    request = urllib.request.Request("https://www.sefaria.org/api/name/Genesis")
    for target in (
        "http://www.sefaria.org/api/name/Genesis",
        "https://evil.example/api/name/Genesis",
        "https://user@sefaria.org/api/name/Genesis",
    ):
        try:
            handler.redirect_request(request, None, 302, "Found", {}, target)
        except urllib.error.URLError as exc:
            assert "disallowed redirect" in str(exc)
        else:
            raise AssertionError(target)
    allowed = handler.redirect_request(
        request, None, 302, "Found", {}, "https://sefaria.org/api/name/Genesis"
    )
    assert allowed is not None
    assert allowed.full_url == "https://sefaria.org/api/name/Genesis"
    opener = build_sefaria_opener()
    redirect = next(handler for handler in opener.handlers if isinstance(handler, SefariaRedirectHandler))
    https = next(handler for handler in opener.handlers if isinstance(handler, urllib.request.HTTPSHandler))
    assert redirect.max_redirections == 3
    assert https._context.minimum_version == ssl.TLSVersion.TLSv1_2


def test_retry_after_stays_inside_the_deadline():
    class Response:
        def __init__(self, body: bytes, status: int = 200) -> None:
            self._body = body
            self.status = status

        def read(self, amount: int = -1) -> bytes:
            data, self._body = self._body[:amount], self._body[amount:]
            return data

        def close(self) -> None:
            return None

    class Opener:
        def __init__(self, items: list) -> None:
            self.items = list(items)

        def open(self, request, timeout=None):
            item = self.items.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    clock = {"monotonic": 0.0, "wall": 1_700_000_000.0}
    slept: list[float] = []

    def monotonic() -> float:
        return clock["monotonic"]

    def wall() -> float:
        return clock["wall"]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["monotonic"] += seconds
        clock["wall"] += seconds

    headers = EmailMessage()
    headers["Retry-After"] = "1"
    busy = urllib.error.HTTPError(
        "https://www.sefaria.org/api/name/X",
        429,
        "Too Many",
        headers,
        io.BytesIO(b'{"error":"slow"}'),
    )
    payload = _default_fetch(
        "https://www.sefaria.org/api/name/X",
        12,
        opener=Opener([busy, Response(b'{"is_ref": true, "ref": "Chullin 91a"}')]),
        sleep=sleep,
        monotonic=monotonic,
        wall=wall,
    )
    assert slept == [1.0]
    assert payload["ref"] == "Chullin 91a"

    late = EmailMessage()
    late["Retry-After"] = "100"
    denied = urllib.error.HTTPError(
        "https://www.sefaria.org/api/name/X",
        503,
        "Unavailable",
        late,
        io.BytesIO(b"{}"),
    )
    slept.clear()
    try:
        _default_fetch(
            "https://www.sefaria.org/api/name/X",
            12,
            opener=Opener([denied]),
            sleep=sleep,
            monotonic=monotonic,
            wall=wall,
        )
    except NetworkError as exc:
        assert "503" in str(exc)
    else:
        raise AssertionError("long Retry-After was followed")
    assert slept == []


def test_cache_drops_invalid_entries_and_writes_atomically(tmp_path: Path):
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "entries": {
                    "good": {
                        "query": "Chullin 91a",
                        "status": "verified",
                        "canonical": "Chullin 91a",
                        "url": "https://www.sefaria.org/Chullin.91a",
                        "snippet": "Rav",
                        "message": "verified",
                        "language": "en",
                    },
                    "transient": {"query": "Chullin 91a", "status": "unavailable", "message": "down"},
                    "shapeless": {"status": "not_found"},
                },
            }
        ),
        encoding="utf-8",
    )
    cache = ResultCache(path)
    assert set(cache.entries) == {"good"}
    cache.put("also", {"query": "Bava Batra 10a", "status": "not_found", "message": "missing"})
    cache.save()
    assert not list(path.parent.glob("*.tmp"))
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert set(loaded["entries"]) == {"good", "also"}
    assert loaded["entries"]["also"]["status"] == "not_found"
