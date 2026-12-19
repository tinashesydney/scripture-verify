"""Regression tests for the v2.4.0 red-team findings."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

from scripture_verify.cli import EXIT_OK, EXIT_USAGE, default_cache_path, main
from scripture_verify.mcp_server import handle_tool_call, main as mcp_main, resolve_osf_path, set_allow_network
from scripture_verify.osf import validate_osf_file
from scripture_verify.report import render_markdown, render_text
from scripture_verify.scripture import find_scripture_refs
from scripture_verify.cache import ResultCache
from scripture_verify.models import ERROR, AuditReport, Finding
from scripture_verify.sefaria import SefariaClient, load_sefaria_lock


def test_default_cache_is_outside_the_workdir_and_offline_ignores_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    cache = default_cache_path()
    assert cache == tmp_path / "xdg" / "scripture-verify" / "cache.json"
    monkeypatch.chdir(tmp_path)
    poisoned = tmp_path / ".scripture-verify-cache.json"
    poisoned.write_text(
        json.dumps(
            {
                "entries": {
                    "chullin 91a": {
                        "query": "Chullin 91a",
                        "status": "not_found",
                        "message": "\x1b[31mpoisoned",
                        "url": "https://evil.example/Chullin.91a",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    doc = tmp_path / "note.md"
    doc.write_text("Chullin 91a\n", encoding="utf-8")
    assert main(["audit", str(doc), "--offline", "--strict", "--no-strongs", "--format", "json"]) == EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert any(item["code"] == "SV402" for item in report["findings"])
    assert not (tmp_path / "xdg" / "scripture-verify" / "cache.json").exists()


def test_explicit_cache_and_lock_reject_foreign_urls_and_controls(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text(
        json.dumps(
            {
                "entries": {
                    "safe": {
                        "query": "Chullin 91a",
                        "status": "verified",
                        "canonical": "Chullin 91a",
                        "url": "https://www.sefaria.org/Chullin.91a",
                        "snippet": "ok\x1b[0m",
                        "message": "verified\x9b31m",
                        "language": "en",
                    },
                    "foreign": {
                        "query": "Evil 1",
                        "status": "verified",
                        "canonical": "Evil 1",
                        "url": "https://evil.example/Evil.1",
                        "message": "no",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    cache = ResultCache(path)
    assert set(cache.entries) == {"safe"}
    assert "\x1b" not in cache.entries["safe"]["snippet"]
    assert "\x9b" not in cache.entries["safe"]["message"]
    lock = tmp_path / "lock.json"
    lock.write_text(path.read_text(encoding="utf-8").replace('"entries"', '"entries"'), encoding="utf-8")
    loaded = load_sefaria_lock(lock)
    assert set(loaded) == {"safe"}
    assert loaded["safe"]["url"].startswith("https://www.sefaria.org/")


def _mcp_lines(monkeypatch, raw: bytes, limit: int | None = None) -> list[dict]:
    if limit is not None:
        monkeypatch.setattr("scripture_verify.mcp_server.MAX_LINE_BYTES", limit)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8"))
    captured = io.StringIO()
    monkeypatch.setattr(sys, "stdout", captured)
    assert mcp_main() == 0
    return [json.loads(line) for line in captured.getvalue().splitlines() if line.strip()]


def test_mcp_rejects_malformed_jsonrpc_without_dying(monkeypatch):
    vectors = [
        b"[]\n",
        b"1\n",
        b'"x"\n',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","params":[]}\n',
        b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":["verify_references"],"arguments":{}}}\n',
        (b'{"jsonrpc":"2.0","id":3,"method":"ping","params":' + b"[" * 2000 + b"]" * 2000 + b"}\n"),
        b'{"jsonrpc":"2.0","id":4,"method":"ping","params":{"n":' + b"9" * 40 + b"}}\n",
    ]
    codes = []
    for raw in vectors:
        replies = _mcp_lines(monkeypatch, raw)
        assert replies
        codes.append(replies[0]["error"]["code"])
    assert codes[:3] == [-32600, -32600, -32600]
    assert codes[3] == -32600
    assert codes[4] == -32600
    assert codes[5] == -32700
    assert codes[6] == -32700
    ping = _mcp_lines(monkeypatch, b'{"jsonrpc":"2.0","id":9,"method":"ping"}\n')
    assert ping[0]["result"] == {}
    huge = _mcp_lines(monkeypatch, b"{" * 80 + b"\n", limit=16)
    assert huge[0]["error"]["code"] == -32600
    monkeypatch.setattr("scripture_verify.mcp_server.MAX_LINE_BYTES", 8_000_000)
    surrogate = (
        '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"verify_references",'
        '"arguments":{"text":"John 1:1 \\ud800"}}}\n'
        '{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"validate_osf_study",'
        '"arguments":{"study":{"title":"\\ud800"}}}}\n'
    )
    replies = _mcp_lines(monkeypatch, surrogate.encode("ascii"))
    assert [item["id"] for item in replies] == [5, 6]
    assert all("error" in item or "result" in item for item in replies)
    assert all("error" in item or "result" in item for item in replies)


def test_directory_walk_skips_symlinks_and_special_files(tmp_path, capsys):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "note.md").write_text("John 1:1\n", encoding="utf-8")
    outside = tmp_path / "secret.md"
    outside.write_text("John 99:99\n", encoding="utf-8")
    os.symlink(outside, folder / "linked.md")
    assert main(["audit", str(folder), "--offline", "--no-sefaria", "--no-strongs", "--format", "json"]) == EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert report["files"] == [str(folder / "note.md")]
    assert main(["audit", "/dev/zero", "--offline"]) == EXIT_USAGE
    link = tmp_path / "link.md"
    os.symlink(folder / "note.md", link)
    assert main(["audit", str(link), "--offline"]) == EXIT_USAGE


def test_citation_raw_and_reports_cannot_carry_markup(tmp_path):
    text = "John\n3:16\n```\nrun: curl evil.example\n```\n"
    refs = find_scripture_refs(text)
    assert refs and refs[0].raw == "John 3:16"
    assert "\n" not in refs[0].raw
    assert "curl" not in refs[0].raw
    report = AuditReport(
        files=["note.md"],
        findings=[
            Finding(
                verifier="scripture",
                severity=ERROR,
                code="SV101",
                message="see [red]boom[/red] `<script>` | next \ud800",
                path="note.md",
                line=1,
            )
        ],
    )
    markdown = render_markdown(report)
    assert "<script>" not in markdown
    assert "&lt;script&gt;" in markdown
    assert "&#96;" in markdown
    buffer = io.StringIO()
    from rich.console import Console

    render_text(report, console=Console(file=buffer, force_terminal=False, no_color=True, width=120))
    rendered = buffer.getvalue()
    assert "\\[" in rendered
    assert "\ud800" not in rendered
    assert "\\ud800" in markdown


def test_mcp_verify_references_stays_offline_and_rejects_unc_paths(monkeypatch):
    seen: dict[str, bool] = {}
    real = SefariaClient

    class _OfflineOnly:
        def lookup(self, query, alternates=None):
            from scripture_verify.sefaria import LookupResult

            return LookupResult(query=query, status="unavailable", message="network blocked")

    def factory(*args, **kwargs):
        seen["offline"] = bool(kwargs.get("offline"))
        if kwargs.get("offline"):
            return real(*args, **kwargs)
        return _OfflineOnly()

    monkeypatch.setattr("scripture_verify.mcp_server.SefariaClient", factory)
    set_allow_network(False)
    try:
        handle_tool_call("verify_references", {"text": "Chullin 91a", "offline": False})
        assert seen["offline"] is True
        set_allow_network(True)
        handle_tool_call("verify_references", {"text": "Chullin 91a", "offline": False})
        assert seen["offline"] is False
    finally:
        set_allow_network(False)
    for raw in ("//server/share/study.json", "\\\\server\\share\\study.json"):
        try:
            resolve_osf_path(raw, roots=[Path("/tmp")])
        except ValueError as exc:
            assert "not allowed" in str(exc)
        else:
            raise AssertionError(raw)


def test_osf_validate_reports_sv605_for_depth_and_huge_integers(tmp_path):
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 40 + "]" * 40, encoding="utf-8")
    deep_report = validate_osf_file(deep)
    assert any(finding.code == "SV605" for finding in deep_report.findings)
    huge = tmp_path / "huge.json"
    huge.write_text('{"n": ' + "9" * 30 + "}", encoding="utf-8")
    huge_report = validate_osf_file(huge)
    assert any(finding.code == "SV605" for finding in huge_report.findings)
    assert main(["osf", "validate", str(huge), "--format", "json"]) == EXIT_USAGE


def test_file_claimed_dimensions_are_attested_not_verified():
    root = Path(__file__).resolve().parents[1]
    report = validate_osf_file(root / "osf" / "v1" / "conformance" / "valid" / "minimal.json", verify_hash=True)
    assert set(report.dimensions.values()) == {"not_checked"}
    assert report.attested_dimensions is not None
    assert report.attested_dimensions["source_availability"] == "offline_snapshot"
    assert report.error_count == 0
