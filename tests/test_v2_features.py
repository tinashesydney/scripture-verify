"""Comprehensive v2.0 tests: publisher profiles, versification, SARIF, OSF v1, exit codes, offline snapshot, and MCP server."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripture_verify.audit import AuditOptions, audit_path
from scripture_verify.cli import EXIT_ERRORS, EXIT_OK, EXIT_UNAVAILABLE, EXIT_USAGE, EXIT_WARNINGS, main
from scripture_verify.compliance import check_compliance
from scripture_verify.mcp_server import handle_jsonrpc_message, handle_tool_call
from scripture_verify.osf import compute_content_hash, load_osf_schema, validate_osf_data
from scripture_verify.profiles import PROFILES, get_profile, list_profiles
from scripture_verify.report import render_sarif
from scripture_verify.scripture import find_scripture_refs, scripture_findings
from scripture_verify.sefaria import SefariaClient


# --- 1. Dated Publisher Profiles & Boundary Tests ---

def test_all_four_profiles_registered():
    ids = {p.id for p in list_profiles()}
    assert {
        "lockman-nasb",
        "crossway-esv-2025",
        "biblica-niv",
        "tyndale-nlt",
        "thomas-nelson-nkjv",
    } <= ids
    assert get_profile("thomas-nelson-nkjv").max_book_percent == 50.0
    assert get_profile("crossway-esv-2025").max_book_percent == 50.0
    assert get_profile("crossway-esv-2025").book_percent_operator == "gt"
    for profile_id in ("biblica-niv", "tyndale-nlt", "lockman-nasb"):
        assert get_profile(profile_id).max_book_percent == 100.0
        assert get_profile(profile_id).book_percent_operator == "gte"
    with pytest.raises(ValueError):
        get_profile("nonexistent-publisher")


def test_publisher_percent_boundary_gt_vs_gte():
    # Construct text with exact 25.0% scripture words: 5 quoted words + 15 prose words = 20 total words (25.00%)
    # Note: reference "John 3:16" has 3 word tokens ("John", "3", "16") in prose, so 12 more prose words = 15 prose + 5 quoted = 20 words.
    text = (
        'John 3:16 "For God so loved world" '
        "This prose commentary reflects deeply upon covenant mercy and copyright notice here."
    )
    # Verify our exact math:
    probe = check_compliance(text, "boundary.md")
    assert probe.scripture_percent == 25.0

    # Crossway ESV 2025 and Biblica NIV fail at >= 25.0%
    esv = check_compliance(text, "boundary.md", profile="crossway-esv-2025")
    assert esv.over_percent_limit is True
    assert any(f.code == "SV502" for f in esv.findings)
    assert any(f.code == "SV504" and f.severity == "warning" for f in esv.findings)

    niv = check_compliance(text, "boundary.md", profile="biblica-niv")
    assert niv.over_percent_limit is True
    assert any(f.code == "SV502" for f in niv.findings)
    assert any(f.code == "SV504" and f.severity == "warning" for f in niv.findings)

    # Tyndale NLT uses strict > 25.0%, so exact 25.0% passes
    nlt = check_compliance(text, "boundary.md", profile="tyndale-nlt")
    assert nlt.over_percent_limit is False
    assert not any(f.code == "SV502" for f in nlt.findings)

    # Lockman NASB allows up to 50.0%
    nasb = check_compliance(text, "boundary.md", profile="lockman-nasb")
    assert nasb.over_percent_limit is False


def test_publisher_verse_boundary_500_vs_501():
    # Psalm 119 has 176 verses; 2x Psalm 119 + Psalm 118 (29) + Genesis 1 (31) + Genesis 2 (25) + Genesis 3 (24) + Genesis 4 (26) + Genesis 5 (13) = 500
    base = "Psalm 119; Psalm 119; Psalm 118; Genesis 1; Genesis 2; Genesis 3; Genesis 4; Genesis 5:1-13. Copyright © 2026."
    at_500 = check_compliance(base, "v500.md", profile="crossway-esv-2025")
    assert at_500.verse_occurrences == 500
    assert at_500.over_verse_limit is False

    at_501 = check_compliance(base + " John 3:16.", "v501.md", profile="crossway-esv-2025")
    assert at_501.verse_occurrences == 501
    assert at_501.over_verse_limit is True
    assert any(f.code == "SV501" for f in at_501.findings)

    # Lockman allows up to 1000
    lockman_501 = check_compliance(base + " John 3:16.", "v501.md", profile="lockman-nasb")
    assert lockman_501.over_verse_limit is False


def test_missing_copyright_with_profile():
    text = 'John 3:16 "For God so loved the world." A short study note without attribution.'
    rep = check_compliance(text, "nocopy.md", profile="tyndale-nlt")
    assert rep.missing_copyright is True
    assert any(f.code == "SV503" for f in rep.findings)


# --- 2. Hebrew/English Versification Offsets ---

def test_hebrew_mt_versification_offsets_do_not_false_fail():
    text = "See Malachi 3:24, Joel 4:21, and Psalms 51:21 in the Masoretic Text."
    refs = find_scripture_refs(text)
    assert len(refs) == 3
    assert all(ref.valid for ref in refs)
    findings = scripture_findings(refs, "mt.md")
    assert not any(f.severity == "error" for f in findings)
    sv104 = [f for f in findings if f.code == "SV104"]
    assert len(sv104) == 3


def test_beyond_mt_bounds_still_fails_with_sv101():
    text = "Invalid refs: Malachi 3:25 and Psalms 51:25 and John 3:99."
    refs = find_scripture_refs(text)
    findings = scripture_findings(refs, "bad_mt.md")
    sv101 = [f for f in findings if f.code == "SV101"]
    assert len(sv101) == 3


# --- 3. SARIF 2.1.0 Output ---

def test_sarif_output_is_valid_2_1_0(tmp_path: Path, capsys):
    doc = tmp_path / "study.md"
    doc.write_text("Check John 3:99 and H99999 and Chullin 91a.\n", encoding="utf-8")
    code = main(["audit", str(doc), "--offline", "--strict", "--format", "sarif", "--no-cache"])
    assert code == EXIT_ERRORS
    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["$schema"].endswith("sarif-2.1.0.json")
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "scripture-verify"
    rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert {"SV101", "SV301", "SV402", "SV501"} <= rule_ids
    result_codes = {r["ruleId"] for r in run["results"]}
    assert "SV101" in result_codes
    assert "SV301" in result_codes
    assert run["properties"]["dimensions"]["reference_exists"] == "fail"
    assert run["properties"]["dimensions"]["lexical_occurrence"] == "fail"


# --- 4. Offline Snapshot & Distinct Dimensions / Exit Codes ---

def test_offline_snapshot_verifies_bundled_and_marks_unknown_unavailable(tmp_path: Path, capsys):
    client = SefariaClient(offline=True)
    hit = client.lookup("Chullin 91a")
    assert hit.status == "verified"
    assert hit.cached is True

    hit2 = client.lookup("Pirkei Avot 1:1")
    assert hit2.status == "verified"

    miss = client.lookup("Zevachim 50a")
    assert miss.status == "unavailable"

    # Strict audit on doc with only unknown rabbinic ref returns EXIT_UNAVAILABLE (4), not error (1)
    doc = tmp_path / "unavail.md"
    doc.write_text("See Zevachim 50a for details. Copyright © 2026.\n", encoding="utf-8")
    code = main(["audit", str(doc), "--offline", "--strict", "--format", "json", "--no-cache"])
    assert code == EXIT_UNAVAILABLE
    payload = json.loads(capsys.readouterr().out)
    assert payload["dimensions"]["source_availability"] == "unavailable"
    assert payload["dimensions"]["reference_exists"] == "pass"
    assert any(f["code"] == "SV403" for f in payload["findings"])


def test_strict_warnings_exit_code_2(tmp_path: Path, capsys):
    doc = tmp_path / "open.md"
    doc.write_text(
        'John 3:16ff "For God so loved the world." '
        "This reflection discusses covenant grace, faithfulness, mercy, and redemption at considerable length across many original commentary words so the scripture share stays well under twenty percent. Copyright © Biblica.\n",
        encoding="utf-8",
    )
    code = main(
        [
            "compliance",
            str(doc),
            "--profile",
            "biblica-niv",
            "--strict",
            "--format",
            "json",
        ]
    )
    assert code == EXIT_WARNINGS
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["warnings"] >= 1
    assert any(finding["code"] == "SV103" for finding in payload["findings"])
    assert any(finding["code"] == "SV504" and finding["severity"] == "warning" for finding in payload["findings"])


# --- 5. OSF v1 Schema & Hash Validation ---

def _sample_osf_study() -> dict:
    study = {
        "osf_version": "1.0",
        "id": "abrahamic-covenant-test",
        "title": "Abrahamic Covenant Test Study",
        "language": "en",
        "sources": [
            {"id": "nasb", "label": "NASB 2020", "type": "scripture", "license": "Permission"}
        ],
        "evidence": {
            "verifier": "scripture-verify",
            "verifier_version": "2.0.0",
            "dimensions": {
                "reference_exists": "pass",
                "quotation_match": "not_checked",
                "lexical_occurrence": "pass",
                "permissions_status": "pass",
                "source_availability": "offline_snapshot",
            },
        },
        "rights": {
            "scripture_translation": "NASB 2020",
            "publisher_profile": "lockman-nasb",
            "copyright_notice": "Scripture quotations taken from the NASB. Copyright by The Lockman Foundation.",
            "license": "MIT",
        },
        "passages": [
            {
                "id": "gen-12-1-3",
                "reference": "Genesis 12:1-3",
                "book": "Genesis",
                "text": "Go from your country to the land that I will show you.",
            }
        ],
        "word_studies": [
            {
                "id": "barak-blessing",
                "title": "Blessing (barak)",
                "relationship_type": "lexical_root",
                "steps": [
                    {"role": "hebrew", "term": "barak", "strong": "H1288", "gloss": "to bless"}
                ],
            }
        ],
        "rabbinic_notes": [
            {
                "id": "rashi-gen-12-2",
                "heading": "Rashi on Genesis 12:2",
                "citation": "Rashi on Genesis 12:2",
                "work": "Rashi on Torah",
                "summary": "Three blessings compensate for the hardships of travel.",
            }
        ],
    }
    study["content_hash"] = compute_content_hash(study)
    return study


def test_osf_v1_valid_and_invalid_and_cli(tmp_path: Path, capsys):
    schema = load_osf_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"

    study = _sample_osf_study()
    findings = validate_osf_data(study, verify_hash=True)
    assert not any(f.severity == "error" for f in findings)

    # CLI validation passes
    osf_file = tmp_path / "study.osf.json"
    osf_file.write_text(json.dumps(study), encoding="utf-8")
    assert main(["osf", "validate", str(osf_file), "--verify-hash", "--format", "json"]) == EXIT_OK
    capsys.readouterr()

    # Tampered hash fails with SV602
    tampered = dict(study)
    tampered["title"] = "Tampered Title"
    osf_bad = tmp_path / "tampered.osf.json"
    osf_bad.write_text(json.dumps(tampered), encoding="utf-8")
    assert main(["osf", "validate", str(osf_bad), "--verify-hash", "--format", "json"]) == EXIT_USAGE
    out = json.loads(capsys.readouterr().out)
    assert any(f["code"] == "SV602" for f in out["findings"])


# --- 6. Read-Only MCP Server ---

def test_malformed_strongs_agree_across_json_sarif_and_mcp(tmp_path: Path, capsys):
    doc = tmp_path / "bad.md"
    doc.write_text("G3056x\n", encoding="utf-8")
    assert main(
        ["audit", str(doc), "--offline", "--strict", "--no-sefaria", "--format", "json", "--no-cache"]
    ) == EXIT_ERRORS
    payload = json.loads(capsys.readouterr().out)
    json_hits = [(finding["code"], finding["severity"]) for finding in payload["findings"] if finding["code"] == "SV305"]
    assert json_hits == [("SV305", "error")]
    assert payload["dimensions"]["lexical_occurrence"] == "fail"

    assert main(
        ["audit", str(doc), "--offline", "--strict", "--no-sefaria", "--format", "sarif", "--no-cache"]
    ) == EXIT_ERRORS
    sarif = json.loads(capsys.readouterr().out)
    results = [result for result in sarif["runs"][0]["results"] if result["ruleId"] == "SV305"]
    assert len(results) == 1
    assert results[0]["level"] == "error"
    assert sarif["runs"][0]["properties"]["dimensions"]["lexical_occurrence"] == "fail"
    assert any(rule["id"] == "SV305" for rule in sarif["runs"][0]["tool"]["driver"]["rules"])

    mcp = handle_tool_call("verify_references", {"text": "G3056x", "offline": True})
    mcp_hits = [(finding["code"], finding["severity"]) for finding in mcp["findings"] if finding["code"] == "SV305"]
    assert mcp_hits == json_hits
    assert mcp["dimensions"]["lexical_occurrence"] == "fail"


def test_mcp_server_protocol_and_all_four_tools():
    init_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "scripture-verify"

    list_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert tool_names == {
        "verify_references",
        "check_publisher_compliance",
        "validate_osf_study",
        "lookup_sefaria_cached",
    }

    r1 = handle_tool_call("verify_references", {"text": "John 3:16 and H2617 (chesed) and Chullin 91a.", "offline": True})
    assert r1["dimensions"]["reference_exists"] == "pass"
    assert r1["dimensions"]["lexical_occurrence"] == "pass"

    r2 = handle_tool_call("check_publisher_compliance", {"text": "John 3:16. Copyright © Crossway.", "profile": "crossway-esv-2025"})
    assert r2["compliant"] is True
    assert r2["profile"]["id"] == "crossway-esv-2025"
    assert any(finding["code"] == "SV504" and finding["severity"] == "warning" for finding in r2["findings"])

    notice = "Scripture quotations. Copyright © 2026. Used by permission."
    under_book = handle_tool_call(
        "check_publisher_compliance",
        {"text": f"2 John 1-6. {notice}", "profile": "thomas-nelson-nkjv"},
    )
    assert under_book["compliant"] is True
    assert under_book["report"]["over_book_limit"] is False
    over_book = handle_tool_call(
        "check_publisher_compliance",
        {"text": f"2 John 1-7. {notice}", "profile": "thomas-nelson-nkjv"},
    )
    assert over_book["compliant"] is False
    assert over_book["report"]["over_book_limit"] is True
    assert any(finding["code"] == "SV505" for finding in over_book["findings"])

    r3 = handle_tool_call("validate_osf_study", {"study": _sample_osf_study(), "verify_hash": True})
    assert r3["valid"] is True

    r4 = handle_tool_call("lookup_sefaria_cached", {"ref": "Shabbat 31a"})
    assert r4["status"] == "verified"
    assert r4["canonical"] == "Shabbat 31a"

    # JSON-RPC tools/call wrapper
    rpc_call = handle_jsonrpc_message({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "lookup_sefaria_cached", "arguments": {"ref": "Berakhot 2a"}},
    })
    assert rpc_call is not None
    assert rpc_call["result"]["isError"] is False
    parsed = json.loads(rpc_call["result"]["content"][0]["text"])
    assert parsed["canonical"] == "Berakhot 2a"
