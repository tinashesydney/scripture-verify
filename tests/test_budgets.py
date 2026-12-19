"""Aggregate audit budgets and the shared bounded reader."""

from __future__ import annotations

from pathlib import Path

from scripture_verify.audit import AuditOptions, audit_paths
from scripture_verify.cli import EXIT_USAGE, main
from scripture_verify.scripture import find_scripture_refs
from scripture_verify.textutil import column_number, line_number, prepare_text, read_utf8_bounded


def test_newline_index_matches_a_scan():
    text = "ab\ncd\n\nבראשית\n"
    prepared = prepare_text(text)
    assert prepared.masked.count("\n") == text.count("\n")
    for index in range(len(text) + 1):
        assert line_number(text, index) == text.count("\n", 0, index) + 1
        line_start = text.rfind("\n", 0, index) + 1
        assert column_number(text, index) == index - line_start + 1
    masked_again = prepare_text(text)
    assert masked_again is prepared
    assert len(find_scripture_refs("John 1:1")) == 1


def test_bounded_reader_stops_at_limit(tmp_path: Path):
    path = tmp_path / "note.txt"
    path.write_bytes("abc".encode("utf-8"))
    assert read_utf8_bounded(path, 3) == "abc"
    try:
        read_utf8_bounded(path, 2)
    except ValueError as exc:
        assert "byte limit" in str(exc)
    else:
        raise AssertionError("oversized read was accepted")


def test_refs_and_osf_hash_use_the_bounded_reader(tmp_path: Path, monkeypatch, capsys):
    path = tmp_path / "note.txt"
    path.write_text("John 1:1\n", encoding="utf-8")
    monkeypatch.setattr("scripture_verify.cli.MAX_BYTES", 2)
    assert main(["refs", str(path)]) == EXIT_USAGE
    assert "byte limit" in capsys.readouterr().err
    study = tmp_path / "study.json"
    study.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr("scripture_verify.osf.OSF_MAX_BYTES", 1)
    assert main(["osf", "hash", str(study)]) == EXIT_USAGE
    assert "byte limit" in capsys.readouterr().err


def test_audit_file_count_and_byte_budgets(tmp_path: Path, monkeypatch):
    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("John 1:1\n", encoding="utf-8")
    second.write_text("John 1:2\n", encoding="utf-8")
    monkeypatch.setattr("scripture_verify.audit.MAX_FILES", 1)
    limited = audit_paths([first, second], AuditOptions(sefaria=False, strongs=False))
    assert limited.files == [str(first)]
    assert any("file-count" in finding.message for finding in limited.findings)

    monkeypatch.setattr("scripture_verify.audit.MAX_FILES", 10_000)
    monkeypatch.setattr("scripture_verify.audit.MAX_TOTAL_BYTES", 4)
    stopped = audit_paths([first, second], AuditOptions(sefaria=False, strongs=False))
    assert any("byte budget" in finding.message for finding in stopped.findings)
    assert stopped.compliance == []
