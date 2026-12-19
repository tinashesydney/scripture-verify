"""CLI exit codes and report formats."""

import io
import json
import sys
from pathlib import Path

from scripture_verify.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_help_and_version():
    for argv in (["--help"], ["--version"], ["audit", "--help"]):
        try:
            main(argv)
        except SystemExit as exc:
            assert exc.code == 0
        else:
            raise AssertionError(f"{argv} should exit")


def test_missing_path_and_bad_limits(capsys):
    assert main(["audit", "does-not-exist.md"]) == 3
    assert "not found" in capsys.readouterr().err
    assert main(["compliance", str(EXAMPLES / "clean-note.md"), "--max-percent", "101"]) == 3


def test_sample_strict_offline_fails_and_json_lists_errors(capsys):
    code = main(
        [
            "audit",
            str(EXAMPLES / "sample-study.md"),
            "--offline",
            "--strict",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["errors"] > 0
    messages = " ".join(finding["message"] for finding in report["findings"])
    assert "John 3:99" in messages
    assert "Chullin 999a" in messages
    assert "NotATractate" in messages
    assert "H99999" in messages
    assert "covenant" in messages
    assert "H12a" in messages
    infos = [finding for finding in report["findings"] if finding["severity"] == "info"]
    assert infos
    text_code = main(
        ["audit", str(EXAMPLES / "sample-study.md"), "--offline", "--format", "text", "--no-cache"]
    )
    assert text_code == 0
    rendered = capsys.readouterr().out
    assert "error" in rendered.lower()
    assert "H2617" not in rendered or "Suspicious" in rendered


def test_clean_note_passes_strict(capsys):
    code = main(
        ["audit", str(EXAMPLES / "clean-note.md"), "--offline", "--strict", "--format", "markdown", "--no-cache"]
    )
    assert code == 0
    rendered = capsys.readouterr().out
    assert "0 errors" in rendered


def test_compliance_command_reports_verses(capsys):
    code = main(["compliance", str(EXAMPLES / "clean-note.md"), "--format", "json", "--require-copyright"])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    compliance = report["compliance"][0]
    assert compliance["verse_occurrences"] >= 1
    assert compliance["copyright_notice"] is True


def test_sefaria_offline_cache_round_trip(tmp_path: Path, capsys):
    cache = tmp_path / "cache.json"
    cache.write_text(
        json.dumps(
            {
                "version": 1,
                "entries": {
                    "chullin 91a": {
                        "query": "Chullin 91a",
                        "status": "verified",
                        "canonical": "Chullin 91a",
                        "url": "https://www.sefaria.org/Chullin.91a",
                        "snippet": "Rav Ashi said: the fat is permitted.",
                        "message": "Verified Chullin 91a.",
                        "language": "en",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    code = main(["sefaria", "Chullin 91a", "--offline", "--cache", str(cache), "--format", "json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["canonical"] == "Chullin 91a"
    assert payload["url"] == "https://www.sefaria.org/Chullin.91a"
    assert payload["snippet"].startswith("Rav Ashi said")
    assert payload["cached"] is True
    missing = main(["sefaria", "Bava Batra 10a", "--offline", "--cache", str(cache)])
    assert missing == 4


def test_audit_accepts_multiple_paths(tmp_path: Path, capsys):
    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("John 3:99\n", encoding="utf-8")
    second.write_text("John 3:16. Scripture quotations. Copyright © 2026.\n", encoding="utf-8")
    code = main(
        [
            "audit",
            str(first),
            str(second),
            "--offline",
            "--no-sefaria",
            "--no-strongs",
            "--strict",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["files"] == [str(first), str(second)]
    assert any(finding["code"] == "SV101" for finding in report["findings"])


def test_clean_crossway_strict_exits_zero(tmp_path: Path, capsys):
    doc = tmp_path / "clean.md"
    doc.write_text(
        'John 3:16 "For God so loved the world." '
        "A short original note stays under the quotation ceiling. "
        "Scripture quotations are from the ESV Bible. Copyright © 2001 by Crossway. Used by permission.\n",
        encoding="utf-8",
    )
    code = main(
        [
            "audit",
            str(doc),
            "--offline",
            "--profile",
            "crossway-esv-2025",
            "--strict",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["errors"] == 0
    codes = {finding["code"] for finding in payload["findings"]}
    assert "SV503" not in codes
    advisories = [finding for finding in payload["findings"] if finding["code"] == "SV504"]
    assert advisories and advisories[0]["severity"] == "warning"
    assert payload["summary"]["warnings"] == len(advisories)


def test_json_stdout_is_utf8_when_encoding_is_cp1252(tmp_path: Path, monkeypatch):
    doc = tmp_path / "note.md"
    doc.write_text("covenant (H2617)\n", encoding="utf-8")
    buffer = io.BytesIO()
    wrapper = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", wrapper)
    code = main(
        [
            "audit",
            str(doc),
            "--offline",
            "--no-sefaria",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert code == 0
    wrapper.flush()
    text = buffer.getvalue().decode("utf-8")
    payload = json.loads(text)
    glosses = [finding for finding in payload["findings"] if finding["code"] == "SV302"]
    assert glosses and glosses[0]["severity"] == "warning"
    assert "חֵסֵד" in text


def test_directory_audit_skips_hidden_files(tmp_path: Path, capsys):
    (tmp_path / "note.txt").write_text("John 1:1. King James public domain.\n", encoding="utf-8")
    (tmp_path / ".secret.md").write_text("John 99:99\n", encoding="utf-8")
    nested = tmp_path / ".git"
    nested.mkdir()
    (nested / "hidden.md").write_text("Chullin 999a\n", encoding="utf-8")
    code = main(["audit", str(tmp_path), "--offline", "--strict", "--no-cache", "--format", "json"])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["errors"] == 0
    assert len(report["files"]) == 1
