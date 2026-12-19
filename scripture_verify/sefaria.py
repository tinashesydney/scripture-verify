"""Detect rabbinic citations and check them against the Sefaria API."""

from __future__ import annotations

import html
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from scripture_verify.cache import ResultCache, cache_key, sanitize_lookup_record
from scripture_verify.canon import ALIAS_INDEX, BY_NAME, normalize_alias
from scripture_verify.models import ERROR, INFO, WARNING, Finding
from scripture_verify.scripture import ScriptureRef, parse_ref_at
from scripture_verify.textutil import column_number, line_number, prepare_text
from scripture_verify.version import __version__

API_ROOT = "https://www.sefaria.org"
ALLOWED_SEFARIA_HOSTS = frozenset({"www.sefaria.org", "sefaria.org"})
BODY_LIMIT = 2 * 1024 * 1024
BODY_READ_DEADLINE = 10.0
MAX_REDIRECTS = 3
MAX_FETCH_ATTEMPTS = 3
_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
LOCK_FIX = "scripture-verify sefaria lock PATHS -o sefaria.lock.json"

_SNAPSHOT_PATH = Path(__file__).resolve().parent / "data" / "sefaria_snapshot.json"
_SNAPSHOT_CACHE: dict[str, dict] | None = None


def load_offline_snapshot() -> dict[str, dict]:
    """Load the bundled dated offline Sefaria citation snapshot."""
    global _SNAPSHOT_CACHE
    if _SNAPSHOT_CACHE is not None:
        return _SNAPSHOT_CACHE
    if not _SNAPSHOT_PATH.exists():
        _SNAPSHOT_CACHE = {}
        return _SNAPSHOT_CACHE
    payload = json.loads(_SNAPSHOT_PATH.read_text(encoding="utf-8"))
    entries = payload.get("entries", {})
    _SNAPSHOT_CACHE = entries if isinstance(entries, dict) else {}
    return _SNAPSHOT_CACHE

USER_AGENT = f"scripture-verify/{__version__} (citation-checker)"
TORAH = {"Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy"}

_STOPLIST = {
    "figure", "table", "page", "section", "appendix", "chapter", "item", "note",
    "volume", "part", "type", "form", "level", "grade", "size", "room", "group",
    "class", "series", "number", "version", "phase", "step", "stage", "week",
    "day", "year", "option", "case", "box", "file", "list", "track", "side",
    "line", "point", "scene", "act", "song", "psalm", "psalms",
}


class NetworkError(Exception):
    """The Sefaria request did not return a readable JSON body."""


@dataclass(frozen=True)
class Tractate:
    title: str
    aliases: tuple[str, ...]
    max_daf: int


@dataclass(frozen=True)
class NamedWork:
    title: str
    aliases: tuple[str, ...]
    max_section: int


def _works(*rows: tuple[str, tuple[str, ...], int]) -> tuple[NamedWork, ...]:
    return tuple(NamedWork(title, aliases, limit) for title, aliases, limit in rows)


BAVLI: tuple[Tractate, ...] = (
    Tractate("Berakhot", ("berakhot", "berachot", "berachos", "berakoth", "brachos"), 64),
    Tractate("Shabbat", ("shabbat", "shabbos", "shabbath"), 157),
    Tractate("Eruvin", ("eruvin", "erubin", "eruvin"), 105),
    Tractate("Pesachim", ("pesachim", "pesahim", "pesachim"), 121),
    Tractate("Yoma", ("yoma",), 88),
    Tractate("Sukkah", ("sukkah", "succah"), 56),
    Tractate("Beitzah", ("beitzah", "betzah", "beitzah", "yom tov"), 40),
    Tractate("Rosh Hashanah", ("rosh hashanah", "rosh hashana", "rosh hashanah"), 35),
    Tractate("Taanit", ("taanit", "taanis", "taanith", "ta'anit"), 31),
    Tractate("Megillah", ("megillah", "megilla"), 32),
    Tractate("Moed Katan", ("moed katan", "mo'ed katan", "moed katan"), 29),
    Tractate("Chagigah", ("chagigah", "hagigah"), 27),
    Tractate("Yevamot", ("yevamot", "yevamos", "yevamoth"), 122),
    Tractate("Ketubot", ("ketubot", "kesubos", "kethubot", "ketuboth"), 112),
    Tractate("Nedarim", ("nedarim",), 91),
    Tractate("Nazir", ("nazir",), 66),
    Tractate("Sotah", ("sotah",), 49),
    Tractate("Gittin", ("gittin",), 90),
    Tractate("Kiddushin", ("kiddushin", "qiddushin"), 82),
    Tractate("Bava Kamma", ("bava kamma", "bava kama", "baba kamma", "baba kama"), 119),
    Tractate("Bava Metzia", ("bava metzia", "bava metzi'a", "baba metzia", "baba metzia"), 119),
    Tractate("Bava Batra", ("bava batra", "baba batra"), 176),
    Tractate("Sanhedrin", ("sanhedrin",), 113),
    Tractate("Makkot", ("makkot", "makkos", "makkoth"), 24),
    Tractate("Shevuot", ("shevuot", "shevuos", "shevuoth", "shavuot"), 49),
    Tractate("Avodah Zarah", ("avodah zarah", "avoda zara", "avodah zara", "avoda zarah"), 76),
    Tractate("Horayot", ("horayot", "horayos", "horayoth"), 14),
    Tractate("Zevachim", ("zevachim", "zevahim"), 120),
    Tractate("Menachot", ("menachot", "menachos", "menahot"), 110),
    Tractate("Chullin", ("chullin", "hullin", "chulin"), 142),
    Tractate("Bekhorot", ("bekhorot", "bechorot", "bekhoros"), 61),
    Tractate("Arakhin", ("arakhin", "arachin", "erchin"), 34),
    Tractate("Temurah", ("temurah", "temura"), 34),
    Tractate("Keritot", ("keritot", "kerisos", "kerithoth"), 28),
    Tractate("Meilah", ("meilah", "me'ilah"), 22),
    Tractate("Tamid", ("tamid",), 33),
    Tractate("Niddah", ("niddah", "nidah"), 73),
)

YERUSHALMI: tuple[NamedWork, ...] = _works(
    ("Berakhot", ("berakhot", "berachot"), 30),
    ("Peah", ("peah", "pe'ah"), 30),
    ("Demai", ("demai",), 30),
    ("Kilayim", ("kilayim",), 30),
    ("Sheviit", ("sheviit", "shevi'it"), 30),
    ("Terumot", ("terumot",), 30),
    ("Maasrot", ("maasrot", "ma'asrot"), 30),
    ("Maaser Sheni", ("maaser sheni", "ma'aser sheni"), 30),
    ("Challah", ("challah", "hallah"), 30),
    ("Orlah", ("orlah",), 30),
    ("Bikkurim", ("bikkurim", "bikurim"), 30),
    ("Shabbat", ("shabbat", "shabbos"), 30),
    ("Eruvin", ("eruvin",), 30),
    ("Pesachim", ("pesachim",), 30),
    ("Shekalim", ("shekalim", "sheqalim"), 8),
    ("Yoma", ("yoma",), 30),
    ("Sukkah", ("sukkah",), 30),
    ("Beitzah", ("beitzah",), 30),
    ("Rosh Hashanah", ("rosh hashanah",), 30),
    ("Taanit", ("taanit", "ta'anit"), 30),
    ("Megillah", ("megillah",), 30),
    ("Chagigah", ("chagigah", "hagigah"), 30),
    ("Moed Katan", ("moed katan",), 30),
    ("Yevamot", ("yevamot",), 30),
    ("Ketubot", ("ketubot",), 30),
    ("Nedarim", ("nedarim",), 30),
    ("Nazir", ("nazir",), 30),
    ("Sotah", ("sotah",), 30),
    ("Gittin", ("gittin",), 30),
    ("Kiddushin", ("kiddushin",), 30),
    ("Bava Kamma", ("bava kamma", "baba kamma"), 30),
    ("Bava Metzia", ("bava metzia", "baba metzia"), 30),
    ("Bava Batra", ("bava batra", "baba batra"), 30),
    ("Sanhedrin", ("sanhedrin",), 30),
    ("Makkot", ("makkot",), 30),
    ("Shevuot", ("shevuot",), 30),
    ("Avodah Zarah", ("avodah zarah",), 30),
    ("Horayot", ("horayot",), 30),
    ("Niddah", ("niddah",), 30),
)

MIDRASH: tuple[NamedWork, ...] = _works(
    ("Bereshit Rabbah", ("bereishit rabbah", "bereshit rabbah", "genesis rabbah", "gen rabbah"), 100),
    ("Shemot Rabbah", ("shemot rabbah", "exodus rabbah", "exod rabbah"), 52),
    ("Vayikra Rabbah", ("vayikra rabbah", "leviticus rabbah", "lev rabbah"), 37),
    ("Bamidbar Rabbah", ("bamidbar rabbah", "numbers rabbah", "num rabbah"), 23),
    ("Devarim Rabbah", ("devarim rabbah", "deuteronomy rabbah", "deut rabbah"), 11),
    ("Shir HaShirim Rabbah", ("shir hashirim rabbah", "shir ha-shirim rabbah", "song of songs rabbah", "canticles rabbah"), 10),
    ("Ruth Rabbah", ("ruth rabbah",), 10),
    ("Eikhah Rabbah", ("eichah rabbah", "eikhah rabbah", "lamentations rabbah", "ekhah rabbah"), 40),
    ("Kohelet Rabbah", ("kohelet rabbah", "koheleth rabbah", "ecclesiastes rabbah"), 12),
    ("Esther Rabbah", ("esther rabbah",), 10),
)

_COMMENTATORS: tuple[tuple[str, str], ...] = (
    (r"rashi", "Rashi"),
    (r"ramban|nachmanides", "Ramban"),
    (r"ibn[ \t]+ezra", "Ibn Ezra"),
    (r"radak|david[ \t]+kim[hc]i|kim[hc]i", "Radak"),
)
_COMMENTATOR_RE = re.compile(
    rf"\b(?:{'|'.join(pattern for pattern, _title in _COMMENTATORS)})\b",
    re.IGNORECASE,
)
_TARGUM_RE = re.compile(
    r"\b(?:targum(?:[ \t]+onkelos)?|onkelos|tg\.?[ \t]*onk(?:elos)?\.?|tg\.?[ \t]*onq(?:elos)?\.?)\b",
    re.IGNORECASE,
)
_TALMUD_PREFIX = r"(?:babylonian[ \t]+talmud|talmud[ \t]+bavli|bavli|bt|b\.)"
_YERU_PREFIX = r"(?:yerushalmi|jerusalem[ \t]+talmud|y\.|j\.|jt)"


def _name_pattern(alias: str) -> str:
    parts = [re.escape(part) for part in re.split(r"[\s'\-]+", alias) if part]
    return r"\.?[\s'\-]+".join(parts)


def _alt_pattern(aliases: tuple[str, ...]) -> str:
    ordered = sorted(set(aliases), key=len, reverse=True)
    return "|".join(_name_pattern(alias) for alias in ordered)


_BAVLI_RE = re.compile(
    rf"\b(?:{_TALMUD_PREFIX}[ \t]+)?(?P<name>{_alt_pattern(tuple(alias for tractate in BAVLI for alias in tractate.aliases))})"
    rf"[ \t]+(?P<num>\d{{1,3}})(?P<amud>[a-z])\b",
    re.IGNORECASE,
)
_YERU_RE = re.compile(
    rf"\b{_YERU_PREFIX}[ \t]+(?P<name>{_alt_pattern(tuple(alias for work in YERUSHALMI for alias in work.aliases))})"
    rf"[ \t]+(?P<chap>\d{{1,3}})[ \t]*[:.][ \t]*(?P<hal>\d{{1,3}})\b",
    re.IGNORECASE,
)
_MIDRASH_RE = re.compile(
    rf"\b(?P<name>{_alt_pattern(tuple(alias for work in MIDRASH for alias in work.aliases))})"
    rf"[ \t]+(?P<chap>\d{{1,3}})[ \t]*[:.][ \t]*(?P<section>\d{{1,3}})\b",
    re.IGNORECASE,
)
_UNKNOWN_PREFIX_RE = re.compile(
    rf"\b{_TALMUD_PREFIX}[ \t]+([A-Z][A-Za-z'’\-]+(?:[ \t]+[A-Z][A-Za-z'’\-]+){{0,2}})[ \t]+(\d{{1,3}})([ab])\b",
    re.IGNORECASE,
)
_BARE_UNKNOWN_RE = re.compile(
    r"\b([A-Z][A-Za-z'’\-]{3,}(?:[ \t]+[A-Z][A-Za-z'’\-]+){0,2})[ \t]+(\d{1,3})([ab])\b"
)
_UNKNOWN_MIDRASH_RE = re.compile(
    r"\b([A-Z][A-Za-z'’\-]+(?:[ \t]+[A-Z][A-Za-z'’\-]+){0,3})[ \t]+Rabbah[ \t]+(\d{1,3})[ \t]*[:.][ \t]*(\d{1,3})\b"
)


def _index_by_alias(works: tuple[Tractate, ...] | tuple[NamedWork, ...]) -> dict[str, Tractate | NamedWork]:
    index: dict[str, Tractate | NamedWork] = {}
    for work in works:
        for alias in work.aliases:
            index[re.sub(r"[^a-z0-9]+", "", alias.lower())] = work
    return index


_BAVLI_INDEX = _index_by_alias(BAVLI)
_YERU_INDEX = _index_by_alias(YERUSHALMI)
_MIDRASH_INDEX = _index_by_alias(MIDRASH)


def _fold_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


@dataclass
class RabbinicHit:
    """A rabbinic citation found in a manuscript."""

    raw: str
    query: str
    line: int
    kind: str
    start: int
    end: int
    alternates: tuple[str, ...] = ()
    local_error: str | None = None


@dataclass
class LookupResult:
    """Outcome of one Sefaria lookup."""

    query: str
    status: str
    canonical: str | None = None
    url: str | None = None
    snippet: str | None = None
    message: str = ""
    language: str | None = None
    cached: bool = False

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "status": self.status,
            "canonical": self.canonical,
            "url": self.url,
            "snippet": self.snippet,
            "message": self.message,
            "language": self.language,
            "cached": self.cached,
        }

    def to_cache(self) -> dict:
        payload = self.to_dict()
        payload.pop("cached", None)
        return payload


def ref_to_path(ref: str) -> str:
    """Turn a Sefaria ref into the dotted path used in site and API URLs."""

    cleaned = ref.strip().replace(":", ".")
    match = re.match(r"^(.*\D)\s+(\d.*)$", cleaned)
    if not match:
        return re.sub(r"\s+", "_", cleaned)
    title = re.sub(r"\s+", "_", match.group(1).strip())
    section = match.group(2).strip().replace(" ", ".")
    return f"{title}.{section}"


def sefaria_url(ref: str) -> str:
    return f"{API_ROOT}/{ref_to_path(ref)}"


def refs_equal(left: str, right: str) -> bool:
    def norm(value: str) -> str:
        folded = value.lower().replace(":", ".")
        folded = folded.replace("–", "-").replace("—", "-")
        return re.sub(r"[._\s]+", " ", folded).strip()

    return norm(left) == norm(right)


class SefariaRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow at most three HTTPS redirects that stay on Sefaria."""

    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or parsed.username or parsed.password or host not in ALLOWED_SEFARIA_HOSTS:
            raise urllib.error.URLError(f"disallowed redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def build_sefaria_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        SefariaRedirectHandler(),
        urllib.request.HTTPSHandler(context=_ssl_context()),
    )


_OPENER = build_sefaria_opener()


def _set_read_timeout(response: object, seconds: float) -> None:
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None) if fp is not None else None
    sock = getattr(raw, "_sock", None) if raw is not None else None
    if sock is None:
        return
    try:
        sock.settimeout(max(seconds, 0.001))
    except (OSError, AttributeError):
        return


def _read_bounded(
    response: object,
    *,
    limit: int = BODY_LIMIT,
    deadline: float = BODY_READ_DEADLINE,
    monotonic=time.monotonic,
) -> bytes:
    """Read at most ``limit + 1`` bytes, then reject an oversized or slow body."""

    started = monotonic()
    _set_read_timeout(response, deadline)
    data = response.read(limit + 1)  # type: ignore[attr-defined]
    if monotonic() - started > deadline:
        raise NetworkError("Sefaria response exceeded the 10s read deadline")
    if len(data) > limit:
        raise NetworkError("Sefaria response exceeds the 2 MiB body limit")
    return data


def _retry_after_seconds(headers: object, *, wall_now: float) -> float | None:
    if headers is None or not hasattr(headers, "get"):
        return None
    raw = headers.get("Retry-After")
    if raw is None:
        return None
    text = str(raw).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when - datetime.fromtimestamp(wall_now, timezone.utc)).total_seconds()


def _payload_from_body(raw: bytes, status: int | None) -> dict:
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise NetworkError("Sefaria returned non-JSON") from exc
    if not isinstance(payload, dict):
        raise NetworkError("Sefaria returned an unexpected payload")
    if status is not None:
        payload["_status"] = status
        if status not in (200, 404):
            payload["_definitive"] = False
    return payload


def _default_fetch(
    url: str,
    timeout: float,
    *,
    opener: urllib.request.OpenerDirector | None = None,
    sleep=time.sleep,
    monotonic=time.monotonic,
    wall=time.time,
) -> dict:
    """GET ``url`` with a bounded deadline, capped body, and Retry-After retries.

    HTTP 408, 429, and 5xx are network failures. They are not returned as
    cacheable payloads. HTTP 404 with a JSON object is a definitive miss.
    """

    chosen = opener or _OPENER
    deadline = monotonic() + max(float(timeout), 0.1)
    attempt = 0
    while True:
        attempt += 1
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise NetworkError("Sefaria request exceeded the deadline")
        request = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            response = chosen.open(request, timeout=min(float(timeout), remaining))
        except urllib.error.HTTPError as exc:
            try:
                raw = _read_bounded(
                    exc,
                    deadline=min(BODY_READ_DEADLINE, max(remaining, 0.001)),
                    monotonic=monotonic,
                )
            finally:
                close = getattr(exc, "close", None)
                if close is not None:
                    close()
            code = int(exc.code)
            remaining = deadline - monotonic()
            if code in _RETRYABLE_STATUS and attempt < MAX_FETCH_ATTEMPTS:
                wait = _retry_after_seconds(exc.headers, wall_now=wall())
                if wait is not None and 0 <= wait <= remaining:
                    sleep(wait)
                    continue
            if code in _RETRYABLE_STATUS or 500 <= code <= 599:
                raise NetworkError(f"Sefaria returned HTTP {code}")
            return _payload_from_body(raw, code)
        except urllib.error.URLError as exc:
            raise NetworkError(str(exc.reason)) from exc
        try:
            raw = _read_bounded(
                response,
                deadline=min(BODY_READ_DEADLINE, max(remaining, 0.001)),
                monotonic=monotonic,
            )
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                close()
        status = getattr(response, "status", None)
        if isinstance(status, int) and status in _RETRYABLE_STATUS:
            raise NetworkError(f"Sefaria returned HTTP {status}")
        return _payload_from_body(raw, status if isinstance(status, int) else 200)


class SefariaClient:
    """Polite Sefaria client with an on-disk cache and an offline mode."""

    def __init__(
        self,
        *,
        cache: ResultCache | None = None,
        offline: bool = False,
        timeout: float = 12.0,
        min_interval: float = 0.4,
        fetch=None,
        sleep=time.sleep,
        monotonic=time.monotonic,
        lock: dict[str, dict] | None = None,
    ) -> None:
        self.cache = cache
        self.offline = offline
        self.lock = lock
        self.timeout = timeout
        self.min_interval = min_interval
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request: float | None = None
        self._fetch_impl = fetch or (lambda url: _default_fetch(url, timeout))

    def _pace(self) -> None:
        if self.min_interval <= 0:
            return
        now = self._monotonic()
        if self._last_request is not None:
            wait = self.min_interval - (now - self._last_request)
            if wait > 0:
                self._sleep(wait)
                now = self._monotonic()
        self._last_request = now

    def _request(self, url: str) -> dict:
        self._pace()
        try:
            payload = self._fetch_impl(url)
        except NetworkError:
            raise
        except Exception as exc:
            raise NetworkError(str(exc)) from exc
        if not isinstance(payload, dict):
            raise NetworkError("Sefaria returned an unexpected payload")
        if payload.get("_definitive") is False:
            status = payload.get("_status")
            raise NetworkError(f"Sefaria returned HTTP {status}")
        status = payload.get("_status")
        if isinstance(status, int) and (status in {408, 429} or 500 <= status <= 599):
            raise NetworkError(f"Sefaria returned HTTP {status}")
        return payload

    def lookup(self, query: str, alternates: list[str] | None = None) -> LookupResult:
        candidates: list[str] = []
        for item in [query, *(alternates or [])]:
            if item and item not in candidates:
                candidates.append(item)
        if self.lock is not None:
            locked = None
            for item in candidates:
                hit = self.lock.get(cache_key(item))
                if hit and str(hit.get("status")) in {"verified", "not_found"}:
                    locked = hit
                    break
            if locked is not None:
                return LookupResult(
                    query=query,
                    status=str(locked.get("status")),
                    canonical=locked.get("canonical"),
                    url=locked.get("url"),
                    snippet=locked.get("snippet"),
                    message=str(locked.get("message") or ""),
                    language=locked.get("language"),
                    cached=True,
                )
            if self.offline:
                return LookupResult(
                    query=query,
                    status="not_in_lock",
                    message=(
                        f"{query} is missing from the Sefaria lockfile. Fix: {LOCK_FIX}"
                    ),
                )
        if self.cache is not None:
            for item in candidates:
                cached = self.cache.get(cache_key(item))
                if cached and cached.get("status") in {"verified", "not_found"}:
                    result = LookupResult(
                        query=query,
                        status=str(cached.get("status")),
                        canonical=cached.get("canonical"),
                        url=cached.get("url"),
                        snippet=cached.get("snippet"),
                        message=str(cached.get("message") or ""),
                        language=cached.get("language"),
                        cached=True,
                    )
                    return result
        if self.offline:
            snapshot = load_offline_snapshot()
            for item in candidates:
                snap = snapshot.get(cache_key(item))
                if snap and snap.get("status") == "verified":
                    return LookupResult(
                        query=query,
                        status="verified",
                        canonical=snap.get("canonical"),
                        url=snap.get("url"),
                        snippet=snap.get("snippet"),
                        message=str(snap.get("message") or ""),
                        language=snap.get("language"),
                        cached=True,
                    )
            return LookupResult(
                query=query,
                status="unavailable",
                message=f"{query} could not be checked against Sefaria (offline, not in cache or bundled snapshot).",
            )

        saw_network = False
        network_message = ""
        for candidate in candidates:
            try:
                resolved = self._resolve_name(candidate)
            except NetworkError as exc:
                saw_network = True
                network_message = str(exc)
                continue
            if not resolved:
                continue
            try:
                fetched = self._fetch_text(resolved)
            except NetworkError as exc:
                saw_network = True
                network_message = str(exc)
                continue
            if fetched is None:
                continue
            got, snippet, language = fetched
            if not refs_equal(got, resolved):
                result = LookupResult(
                    query=query,
                    status="not_found",
                    canonical=got,
                    message=f"Sefaria returned {got} instead of {resolved}.",
                )
                self._store(candidates, result)
                return result
            url = sefaria_url(got)
            snippet_bit = f' "{snippet}"' if snippet else ""
            result = LookupResult(
                query=query,
                status="verified",
                canonical=got,
                url=url,
                snippet=snippet,
                language=language,
                message=f"Verified {got}.{snippet_bit}".rstrip(),
            )
            self._store([*candidates, got], result)
            return result
        if saw_network:
            return LookupResult(
                query=query,
                status="unavailable",
                message=f"Could not reach Sefaria to verify {query}: {network_message}",
            )
        result = LookupResult(
            query=query,
            status="not_found",
            message=f"Sefaria has no reference matching {query}.",
        )
        self._store(candidates, result)
        return result

    def _store(self, keys: list[str], result: LookupResult) -> None:
        if self.cache is None or result.status not in {"verified", "not_found"}:
            return
        payload = result.to_cache()
        for key in {cache_key(item) for item in keys if item}:
            self.cache.put(key, payload)

    def _resolve_name(self, query: str) -> str | None:
        url = f"{API_ROOT}/api/name/{urllib.parse.quote(query, safe='')}"
        payload = self._request(url)
        if payload.get("error"):
            return None
        if payload.get("is_ref") and payload.get("ref"):
            return str(payload["ref"])
        return None

    def _fetch_text(self, ref: str) -> tuple[str, str, str] | None:
        path = urllib.parse.quote(ref_to_path(ref), safe="._")
        v3_url = f"{API_ROOT}/api/v3/texts/{path}?version=english"
        v2_url = f"{API_ROOT}/api/texts/{path}"
        try:
            primary = self._request(v3_url)
        except NetworkError:
            primary = {"error": "network"}
        if not primary.get("error") and primary.get("ref"):
            snippet, language = _snippet_from(primary)
            if not snippet:
                try:
                    secondary = self._request(v2_url)
                except NetworkError:
                    secondary = {}
                if not secondary.get("error"):
                    extra, extra_language = _snippet_from(secondary)
                    if extra:
                        snippet, language = extra, extra_language
            return str(primary["ref"]), snippet, language
        secondary = self._request(v2_url)
        if secondary.get("error") or not secondary.get("ref"):
            return None
        snippet, language = _snippet_from(secondary)
        return str(secondary["ref"]), snippet, language


def _first_string(node: object, limit: int = 800) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        parts: list[str] = []
        total = 0
        for item in node:
            part = _first_string(item, limit)
            if part:
                parts.append(part)
                total += len(part)
            if total > limit:
                break
        return " ".join(parts)
    return ""


def _clean_snippet(text: str) -> str:
    plain = re.sub(r"<[^>]+>", "", text)
    plain = html.unescape(plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) <= 240:
        return plain
    cut = plain[:240]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"


def _snippet_from(payload: dict) -> tuple[str, str]:
    versions = payload.get("versions")
    if isinstance(versions, list):
        for language in ("en", "he"):
            for version in versions:
                if not isinstance(version, dict) or version.get("language") != language:
                    continue
                text = _clean_snippet(_first_string(version.get("text")))
                if text:
                    return text, language
    text = _clean_snippet(_first_string(payload.get("text")))
    if text:
        return text, "en"
    return "", ""


class _Cover:
    """Non-overlapping span index with linear mark and search.

    ``bytearray.find`` walks each candidate once. Marking a span is
    proportional to its length, so a manuscript of short citations stays
    linear in the input instead of comparing every hit with every earlier hit.
    """

    def __init__(self, length: int) -> None:
        self._marks = bytearray(max(0, length))

    def overlaps(self, start: int, end: int) -> bool:
        if end <= start or not self._marks:
            return False
        start = max(0, start)
        end = min(len(self._marks), end)
        if end <= start:
            return False
        return self._marks.find(1, start, end) != -1

    def add(self, start: int, end: int) -> None:
        if end <= start or not self._marks:
            return
        start = max(0, start)
        end = min(len(self._marks), end)
        if end > start:
            self._marks[start:end] = b"\x01" * (end - start)


def _occupied(start: int, end: int, spans: list[tuple[int, int]] | _Cover) -> bool:
    if isinstance(spans, _Cover):
        return spans.overlaps(start, end)
    return any(start < right and left < end for left, right in spans)


def _scripture_point(ref: ScriptureRef) -> str:
    book = BY_NAME[ref.book]
    span = ref.spans[0]
    if ref.explicit_verses:
        return f"{book.sefaria_name} {span.start_chapter}:{span.start_verse}"
    return f"{book.sefaria_name} {span.start_chapter}"


def _bookish(name: str) -> bool:
    if name in BY_NAME:
        return True
    return normalize_alias(name) in ALIAS_INDEX


def detect_rabbinic(text: str) -> list[RabbinicHit]:
    """Find Talmud, Midrash, commentary, and Targum citations."""

    prepared = prepare_text(text)
    masked = prepared.masked
    hits: list[RabbinicHit] = []
    spans = _Cover(len(masked))

    def add(hit: RabbinicHit) -> None:
        if spans.overlaps(hit.start, hit.end):
            return
        hits.append(hit)
        spans.add(hit.start, hit.end)

    for match in _COMMENTATOR_RE.finditer(masked):
        title = _commentator_title(match.group(0))
        ref = parse_ref_at(text, match.end())
        if ref is None:
            if _dangling_book(text, match.end()):
                add(
                    RabbinicHit(
                        raw=match.group(0),
                        query=title,
                        line=prepared.line_number(match.start()),
                        kind="commentary",
                        start=match.start(),
                        end=match.end(),
                        local_error=f"{title} citation is missing a chapter and verse.",
                    )
                )
            continue
        raw = text[match.start() : ref.end].strip()
        point = _scripture_point(ref)
        error = ref.problems[0] if ref.problems else None
        add(
            RabbinicHit(
                raw=raw,
                query=f"{title} on {point}",
                line=prepared.line_number(match.start()),
                kind="commentary",
                start=match.start(),
                end=ref.end,
                local_error=error,
            )
        )

    for match in _TARGUM_RE.finditer(masked):
        ref = parse_ref_at(text, match.end())
        if ref is None:
            continue
        raw = text[match.start() : ref.end].strip()
        point = _scripture_point(ref)
        error = ref.problems[0] if ref.problems else None
        if error is None and ref.book not in TORAH:
            error = f"Targum Onkelos covers the Torah; {ref.book} is outside that range."
        add(
            RabbinicHit(
                raw=raw,
                query=f"Onkelos {point}",
                alternates=(f"Targum Onkelos {point}",),
                line=prepared.line_number(match.start()),
                kind="targum",
                start=match.start(),
                end=ref.end,
                local_error=error,
            )
        )

    for match in _MIDRASH_RE.finditer(masked):
        work = _MIDRASH_INDEX.get(_fold_name(match.group("name")))
        if work is None:
            continue
        add(_section_hit(text, match, work, "midrash", f"{work.title} {int(match.group('chap'))}:{int(match.group('section'))}"))

    for match in _UNKNOWN_MIDRASH_RE.finditer(masked):
        if _occupied(match.start(), match.end(), spans):
            continue
        if _MIDRASH_INDEX.get(_fold_name(match.group(0).rsplit("Rabbah", 1)[0])):
            continue
        # Known works already matched. This catches "Foo Rabbah 1:1".
        name = match.group(1)
        if _MIDRASH_INDEX.get(_fold_name(f"{name} rabbah")):
            continue
        add(
            RabbinicHit(
                raw=text[match.start() : match.end()],
                query=text[match.start() : match.end()].strip(),
                line=prepared.line_number(match.start()),
                kind="midrash",
                start=match.start(),
                end=match.end(),
                local_error=f"Unrecognized Midrash Rabbah citation {text[match.start():match.end()].strip()!r}.",
            )
        )

    for match in _YERU_RE.finditer(masked):
        work = _YERU_INDEX.get(_fold_name(match.group("name")))
        if work is None:
            continue
        chapter = int(match.group("chap"))
        halakhah = int(match.group("hal"))
        query = f"Jerusalem Talmud {work.title} {chapter}:{halakhah}"
        error = None
        if chapter < 1 or chapter > work.max_section or halakhah < 1:
            error = (
                f"{query} is outside Jerusalem Talmud {work.title} "
                f"(chapters 1-{work.max_section})."
            )
        add(
            RabbinicHit(
                raw=text[match.start() : match.end()],
                query=query,
                line=prepared.line_number(match.start()),
                kind="yerushalmi",
                start=match.start(),
                end=match.end(),
                local_error=error,
            )
        )

    for match in _BAVLI_RE.finditer(masked):
        tractate = _BAVLI_INDEX.get(_fold_name(match.group("name")))
        if tractate is None or not isinstance(tractate, Tractate):
            continue
        number = int(match.group("num"))
        amud = match.group("amud").lower()
        label = f"{tractate.title} {number}{amud}"
        error = None
        if amud not in {"a", "b"}:
            error = f"{text[match.start():match.end()].strip()} has no Talmud amud {match.group('amud')!r}; use a or b."
        elif number < 1 or number > tractate.max_daf:
            error = f"{label} is outside {tractate.title} (folios go through {tractate.max_daf})."
        add(
            RabbinicHit(
                raw=text[match.start() : match.end()],
                query=label,
                line=prepared.line_number(match.start()),
                kind="bavli",
                start=match.start(),
                end=match.end(),
                local_error=error,
            )
        )

    for match in _UNKNOWN_PREFIX_RE.finditer(masked):
        if _occupied(match.start(), match.end(), spans):
            continue
        if _BAVLI_INDEX.get(_fold_name(match.group(1))):
            continue
        raw = text[match.start() : match.end()]
        add(
            RabbinicHit(
                raw=raw,
                query=raw.strip(),
                line=prepared.line_number(match.start()),
                kind="bavli",
                start=match.start(),
                end=match.end(),
                local_error=f"Unrecognized Talmud tractate in {raw.strip()!r}.",
            )
        )

    for match in _BARE_UNKNOWN_RE.finditer(masked):
        if _occupied(match.start(), match.end(), spans):
            continue
        name = match.group(1)
        if name.lower() in _STOPLIST or _bookish(name) or _BAVLI_INDEX.get(_fold_name(name)):
            continue
        raw = text[match.start() : match.end()]
        add(
            RabbinicHit(
                raw=raw,
                query=raw.strip(),
                line=prepared.line_number(match.start()),
                kind="bavli",
                start=match.start(),
                end=match.end(),
                local_error=f"Unrecognized Talmud tractate in {raw.strip()!r}.",
            )
        )
    hits.sort(key=lambda hit: hit.start)
    return hits


def _commentator_title(surface: str) -> str:
    folded = re.sub(r"\s+", " ", surface.lower()).strip()
    if "ibn" in folded and "ezra" in folded:
        return "Ibn Ezra"
    if folded in {"radak"} or "kim" in folded:
        return "Radak"
    if folded in {"ramban", "nachmanides"}:
        return "Ramban"
    return "Rashi"


def _dangling_book(text: str, index: int) -> bool:
    window = text[index : index + 48]
    lead = re.match(r"[ \t]*(?:,|(?:on|to|ad)\b)[ \t]*([A-Za-z0-9]+)", window, re.IGNORECASE)
    if not lead:
        return False
    token = lead.group(1)
    if token[:1].isdigit():
        return True
    return normalize_alias(token) in ALIAS_INDEX


def _section_hit(text: str, match: re.Match[str], work: NamedWork, kind: str, query: str) -> RabbinicHit:
    chapter = int(match.group("chap"))
    section = int(match.group("section"))
    error = None
    if chapter < 1 or chapter > work.max_section or section < 1:
        error = f"{query} is outside {work.title} (chapters 1-{work.max_section})."
    return RabbinicHit(
        raw=text[match.start() : match.end()],
        query=query,
        line=line_number(text, match.start()),
        kind=kind,
        start=match.start(),
        end=match.end(),
        local_error=error,
    )


def check_sefaria(text: str, path: str, client: SefariaClient) -> list[Finding]:
    """Validate rabbinic citations in ``text``."""

    findings: list[Finding] = []
    for hit in detect_rabbinic(text):
        if hit.local_error:
            findings.append(
                Finding(
                    verifier="sefaria",
                    severity=ERROR,
                    code="SV401",
                    message=hit.local_error,
                    path=path,
                    line=hit.line,
                    column=column_number(text, hit.start),
                    ref=hit.raw,
                    details={"kind": hit.kind, "query": hit.query},
                )
            )
            continue
        result = client.lookup(hit.query, list(hit.alternates))
        if result.status == "verified":
            severity = INFO
            code = "SV402"
        elif result.status == "not_found":
            severity = ERROR
            code = "SV401"
        elif result.status == "not_in_lock":
            severity = WARNING
            code = "SV404"
        else:
            severity = WARNING
            code = "SV403"
        findings.append(
            Finding(
                verifier="sefaria",
                severity=severity,
                code=code,
                message=result.message,
                path=path,
                line=hit.line,
                column=column_number(text, hit.start),
                ref=hit.raw,
                url=result.url,
                details={
                    "kind": hit.kind,
                    "query": hit.query,
                    "status": result.status,
                    "canonical": result.canonical,
                    "snippet": result.snippet,
                    "cached": result.cached,
                },
            )
        )
    return findings


def load_sefaria_lock(path: Path) -> dict[str, dict]:
    """Read a lockfile produced by ``scripture-verify sefaria lock``."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(f"Could not read Sefaria lockfile {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"Sefaria lockfile {path} must be a JSON object.")
    entries = payload.get("entries", payload)
    if not isinstance(entries, dict):
        raise ValueError(f"Sefaria lockfile {path} entries must be a JSON object.")
    normalized: dict[str, dict] = {}
    for key, value in entries.items():
        cleaned = sanitize_lookup_record(value)
        if cleaned is not None:
            normalized[cache_key(str(key))] = cleaned
    return normalized


def build_sefaria_lock(paths: list[Path], client: SefariaClient) -> dict:
    """Resolve rabbinic citations under ``paths`` and return a lockfile document."""

    from scripture_verify.audit import iter_inputs

    entries: dict[str, dict] = {}
    files: list[Path] = []
    for path in paths:
        files.extend(iter_inputs(path))
    if not files:
        raise ValueError("No Markdown, text, or JSON files were found to lock.")
    for item in files:
        text = item.read_text(encoding="utf-8")
        for hit in detect_rabbinic(text):
            if hit.local_error:
                continue
            result = client.lookup(hit.query, list(hit.alternates))
            if result.status != "verified":
                continue
            entries[cache_key(hit.query)] = result.to_cache()
    return {
        "version": 1,
        "generator": f"scripture-verify/{__version__}",
        "entries": entries,
    }
