"""Round 4 review fixes: linear scans, osf verify, levels, JSON edges."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from scripture_verify import derive_dimensions
from scripture_verify.audit import AuditOptions, audit_path
from scripture_verify.cli import EXIT_OK, EXIT_WARNINGS, main
from scripture_verify.compliance import _quote_spans, check_compliance
from scripture_verify.diagnostics import DIAGNOSTICS, emitted_severity, help_uri
from scripture_verify.jcs import canonical_dumps
from scripture_verify.mcp_server import handle_tool_call
from scripture_verify.osf import loads_osf_json, validate_osf_data, verify_osf_file
from scripture_verify.report import render_sarif
from scripture_verify.scripture import find_scripture_refs, scripture_findings
from scripture_verify.sefaria import detect_rabbinic
from scripture_verify.strongs import check_strongs
from scripture_verify.version import __version__

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"

# Pins verified to declare `using: node24` (or, for the PyPI publisher, a
# composite action whose setup-python step is the Node 24 v6 line).
_NODE24_USES = {
    "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09": "v5.1.0",
    "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1": "v6.3.0",
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9": "v7.0.2",
    "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333": "v8.0.2",
    "github/codeql-action/upload-sarif@9e907b5e64f6b83e7804b09294d44122997950d6": "v4.32.3",
    "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086": "v1.14.3",
}


def test_quote_and_talmud_scans_finish_a_megabyte_under_two_seconds():
    def german(size: int) -> str:
        return ("„alpha“ " * (size // 8 + 1))[:size]

    def curly(size: int) -> str:
        return "“" * size

    def talmud(size: int) -> str:
        unit = "Chullin 91a. "
        return (unit * (size // len(unit) + 1))[:size]

    def timed(fn, text: str) -> tuple[object, float]:
        fn(text[:1000])
        started = time.perf_counter()
        result = fn(text)
        return result, time.perf_counter() - started

    # Pathological quote inputs finish with no spans. A scanner that retries
    # every opener against the rest of the manuscript is quadratic here.
    german_spans, german_elapsed = timed(_quote_spans, german(1_000_000))
    curly_spans, curly_elapsed = timed(_quote_spans, curly(1_000_000))
    paired = '"alpha" ' * 125_000
    paired_spans, paired_elapsed = timed(_quote_spans, paired)
    assert german_spans == []
    assert curly_spans == []
    assert len(paired) == 1_000_000
    assert len(paired_spans) == 125_000
    assert german_elapsed < 2.0, german_elapsed
    assert curly_elapsed < 2.0, curly_elapsed
    assert paired_elapsed < 2.0, paired_elapsed

    # Four megabytes keeps a quadratic quote scan well above the two-second
    # budget even on a fast runner. Linear scans stay in the low milliseconds,
    # so the timeout does not depend on a sub-millisecond ratio.
    for name, text in (("german", german(4_000_000)), ("unclosed-curly", curly(4_000_000))):
        spans, elapsed = timed(_quote_spans, text)
        assert spans == [], name
        assert elapsed < 2.0, (name, elapsed)

    half_hits = detect_rabbinic(talmud(500_000))
    full_text = talmud(1_000_000)
    full_hits, talmud_elapsed = timed(detect_rabbinic, full_text)
    assert half_hits and full_hits
    assert all(hit.query == "Chullin 91a" and hit.kind == "bavli" for hit in full_hits)
    assert abs(len(full_hits) - 2 * len(half_hits)) <= 2
    assert talmud_elapsed < 2.0, talmud_elapsed


def test_lxx_label_is_not_an_english_bounds_error():
    marked = scripture_findings(find_scripture_refs("Jeremiah 38:31 LXX"), "t.md")
    assert not any(finding.code == "SV101" for finding in marked)
    plain = scripture_findings(find_scripture_refs("Jeremiah 38:31"), "t.md")
    assert any(finding.code == "SV101" and finding.severity == "error" for finding in plain)


def test_lemma_before_strongs_number_is_not_a_false_gloss_error():
    assert check_strongs("by pisteuo (G4100)", "t.md") == []
    mismatch = check_strongs("covenant (H2617)", "t.md")
    assert mismatch and mismatch[0].code == "SV302"
    assert mismatch[0].severity == emitted_severity("SV302") == "warning"


def test_catalogue_levels_help_text_and_sarif_help_uri():
    for rule in DIAGNOSTICS.values():
        assert rule.help_text.strip()
        assert rule.fix_hint.strip()
    report = audit_path(
        CONFORMANCE.parents[2] / "examples" / "clean-note.md",
        AuditOptions(offline=True),
    )
    sarif = json.loads(render_sarif(report))
    rules = sarif["runs"][0]["tool"]["driver"]["rules"]
    assert all(rule["help"]["text"] and rule["helpUri"] == help_uri(rule["id"]) for rule in rules)
    assert not any(finding.code == "SV601" and finding.severity == "info" for finding in validate_osf_file_findings())


def validate_osf_file_findings():
    from scripture_verify.osf import validate_osf_file

    return validate_osf_file(CONFORMANCE / "valid" / "minimal.json", verify_hash=True).findings


def test_osf_verify_reports_pointers_and_stronger_attestation(capsys):
    report = verify_osf_file(CONFORMANCE / "valid" / "minimal.json", offline=True)
    assert report.dimension_pointers["reference_exists"] == ["/passages/0/reference"]
    assert any(finding.code == "SV608" for finding in report.findings)
    assert derive_dimensions([], scripture=False, sefaria=False, strongs=False)["reference_exists"] == "not_checked"
    code = main(
        [
            "osf",
            "verify",
            str(CONFORMANCE / "valid" / "minimal.json"),
            "--offline",
            "--strict",
            "--format",
            "json",
        ]
    )
    assert code == EXIT_WARNINGS
    payload = json.loads(capsys.readouterr().out)
    assert payload["dimension_pointers"]["reference_exists"] == ["/passages/0/reference"]
    assert any(item["code"] == "SV608" for item in payload["findings"])


def test_unknown_and_unused_suppressions_warn_on_cli_and_mcp(tmp_path: Path, capsys):
    doc = tmp_path / "note.md"
    doc.write_text("<!-- scripture-verify: disable=SV999,SV101 -->\nJohn 3:16.\n", encoding="utf-8")
    assert main(["audit", str(doc), "--offline", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    notes = [item for item in payload["findings"] if item["code"] == "SV702"]
    assert {item["details"]["suppression_code"] for item in notes} == {"SV999", "SV101"}
    hidden = tmp_path / "hidden.md"
    hidden.write_text("<!-- scripture-verify: disable=SV103 -->\nJohn 3:16ff.\n", encoding="utf-8")
    mcp = handle_tool_call("verify_references", {"text": hidden.read_text(encoding="utf-8"), "offline": True})
    assert not any(item["code"] == "SV103" for item in mcp["findings"])
    assert any(item["code"] == "SV103" for item in mcp["suppressed_findings"])


def test_duplicate_json_keys_and_bom_are_consistent(tmp_path: Path):
    duplicate = '{"osf_version":"1.0","osf_version":"1.0"}'
    try:
        loads_osf_json(duplicate)
    except Exception as exc:
        assert "Duplicate JSON object key" in str(exc)
    else:
        raise AssertionError("duplicate key was accepted")
    minimal = (CONFORMANCE / "valid" / "minimal.json").read_bytes()
    bom = tmp_path / "bom.json"
    bom.write_bytes(b"\xef\xbb\xbf" + minimal)
    report = verify_osf_file(bom, offline=True)
    assert not any(finding.code == "SV601" and "parse" in finding.message.lower() for finding in report.findings)
    assert main(["osf", "validate", str(bom), "--format", "json"]) == EXIT_OK


def test_schema_patterns_match_ajv_ascii_and_end_anchors():
    minimal = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    newline_id = dict(minimal)
    newline_id["id"] = "abc\n"
    findings = validate_osf_data(newline_id)
    assert any(finding.code == "SV601" and "abc\\n" in finding.message for finding in findings)
    arabic = dict(minimal)
    arabic["word_studies"] = [
        {
            "id": "ws",
            "title": "Word",
            "relationship_type": "lexical_root",
            "steps": [{"role": "hebrew", "term": "x", "strong": "H\u0661\u0662\u0663", "gloss": "one"}],
        }
    ]
    strong_findings = validate_osf_data(arabic)
    assert any(finding.code == "SV601" for finding in strong_findings)
    assert canonical_dumps({"n": 1e16}) == '{"n":10000000000000000}'


def test_versions_agree_and_actions_are_node24_pins():
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version: "{__version__}"' in citation
    assert server["version"] == server["packages"][0]["version"] == __version__
    assert 'path = "scripture_verify/version.py"' in pyproject
    pattern = re.compile(r"uses:\s*(\S+)")
    for path in [*(ROOT / ".github" / "workflows").glob("*.yml"), ROOT / "action.yml"]:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = pattern.search(line)
            if match is None:
                continue
            uses = match.group(1)
            if uses.startswith("./"):
                continue
            assert uses in _NODE24_USES, uses
            assert f"# {_NODE24_USES[uses]}" in line


def test_quote_spans_still_count_a_marked_quotation():
    report = check_compliance('John 3:16 "alpha beta gamma"', "q.md")
    assert report.scripture_words == 3
