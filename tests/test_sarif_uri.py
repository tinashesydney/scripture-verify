"""SARIF column kind and percent-encoded result URIs."""

from __future__ import annotations

import json

from scripture_verify.models import ERROR, AuditReport, Finding
from scripture_verify.report import _percent_encode_uri, render_sarif


def test_uri_segments_are_percent_encoded():
    assert _percent_encode_uri("my file.md") == "my%20file.md"
    assert _percent_encode_uri("dir/my file.md") == "dir/my%20file.md"
    hebrew = _percent_encode_uri("בראשית.md")
    assert hebrew.startswith("%D7")
    assert hebrew.endswith(".md")
    assert "/" not in hebrew
    assert _percent_encode_uri("notes#1.md") == "notes%231.md"
    assert _percent_encode_uri("bad\x01name.md") == "bad%01name.md"
    assert _percent_encode_uri("dir/sub/file.md") == "dir/sub/file.md"


def test_sarif_run_uses_unicode_code_points(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    name = "בראשית #.md"
    report = AuditReport(
        files=[name],
        findings=[
            Finding(
                verifier="scripture",
                severity=ERROR,
                code="SV101",
                message="missing verse",
                path=name,
                line=1,
                column=2,
            )
        ],
    )
    sarif = json.loads(render_sarif(report))
    run = sarif["runs"][0]
    assert run["columnKind"] == "unicodeCodePoints"
    uri = run["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == _percent_encode_uri(name)
    assert " " not in uri
    assert "#" not in uri
