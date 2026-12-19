"""Strong's range checks, the Greek denylist, and the bundled lexicon."""

import json
from pathlib import Path

import pytest

from scripture_verify.strongs import (
    GREEK_EXCLUDED_CONCORDANCE_KEYS,
    GREEK_STRONGS_DENYLIST,
    GREEK_UNASSIGNED_NUMBERS,
    check_strongs,
    load_lexicon,
)


def test_range_format_and_gloss():
    findings = check_strongs(
        "hesed (H2617)\ncovenant (H2617)\nlogos (G3056)\nH99999\nG5625\nH12a\n(H1)\nSee H1 above\nH02617\nG-5\n",
        "t.md",
    )
    errors = [finding for finding in findings if finding.severity == "error"]
    messages = " ".join(finding.message for finding in errors)
    assert any(finding.ref == "H2617" and "covenant" in finding.message for finding in errors)
    assert any(finding.ref == "G3056" and finding.severity == "info" for finding in findings)
    assert "H99999" in messages and "H1–H8674" in messages
    assert "G5625" in messages and "G1–G5624" in messages
    assert any(finding.ref == "H12a" for finding in errors)
    assert any(finding.ref == "G-5" for finding in errors)
    assert any(finding.ref == "H1" and finding.severity == "info" for finding in findings)
    assert any("hesed" in finding.message and finding.severity == "info" for finding in findings)
    assert any(finding.ref == "H2617" and "in range" in finding.message for finding in findings)
    assert sum(1 for finding in findings if finding.ref == "H1") == 1
    prose = check_strongs(
        "The Hebrew word hesed (H2617) and the Greek word logos (G3056).",
        "t.md",
    )
    assert all(finding.severity == "info" for finding in prose)


def test_heading_levels_are_ignored():
    assert check_strongs("# H1\n## G2\n### H3\n", "t.md") == []


def test_json_and_csv_extensions(tmp_path: Path):
    extension = tmp_path / "lexicon.json"
    extension.write_text(
        json.dumps({"H2617": {"aliases": ["covenant"]}}),
        encoding="utf-8",
    )
    lexicon = load_lexicon(extension)
    findings = check_strongs("covenant (H2617)", "t.md", lexicon)
    assert findings[0].severity == "info"

    csv_path = tmp_path / "lexicon.csv"
    csv_path.write_text("number,lemma,transliteration,gloss,aliases\nH1285,בְּרִית,berit,covenant,pact\n", encoding="utf-8")
    csv_lexicon = load_lexicon(csv_path)
    pact = check_strongs("pact (H1285)", "t.md", csv_lexicon)
    assert pact[0].severity == "info"

    still_out = check_strongs("H99999", "t.md", lexicon)
    assert still_out[0].severity == "error"


def test_greek_denylist_is_105_entries():
    assert len(GREEK_UNASSIGNED_NUMBERS) == 101
    assert GREEK_UNASSIGNED_NUMBERS == frozenset({2717, *range(3203, 3303)})
    assert GREEK_EXCLUDED_CONCORDANCE_KEYS == frozenset({1400, 1418, 4452, 5104})
    assert GREEK_UNASSIGNED_NUMBERS.isdisjoint(GREEK_EXCLUDED_CONCORDANCE_KEYS)
    assert len(GREEK_STRONGS_DENYLIST) == 105
    assert 2716 not in GREEK_STRONGS_DENYLIST
    assert 2718 not in GREEK_STRONGS_DENYLIST
    assert 3202 not in GREEK_STRONGS_DENYLIST
    assert 3303 not in GREEK_STRONGS_DENYLIST


def _strongs_errors(token: str):
    return [finding for finding in check_strongs(token, "t.md") if finding.severity == "error"]


@pytest.mark.parametrize(
    "token",
    [
        "G2717",
        "G3203",
        "G3302",
        "G1400",
        "G1418",
        "G4452",
        "G5104",
        "G3250",
        "g2717",
        "G03203",
    ],
)
def test_denied_greek_strongs_fail(token: str):
    errors = _strongs_errors(token)
    assert len(errors) == 1
    error = errors[0]
    assert error.code == "SV304"
    assert error.ref == f"G{int(token[1:])}"
    assert "invalid/unassigned Strong's number" in error.message
    infos = [finding for finding in check_strongs(token, "t.md") if finding.severity == "info"]
    assert infos == []


@pytest.mark.parametrize("token", ["G2716", "G2718", "G3202", "G3303", "G1399", "G1401", "G4451", "G4453", "G5103", "G5105", "G5624"])
def test_valid_greek_neighbors_pass(token: str):
    findings = check_strongs(token, "t.md")
    assert not any(finding.severity == "error" for finding in findings)
    assert any(
        finding.severity == "info" and finding.ref == token and finding.code in {"SV302", "SV303"}
        for finding in findings
    )


def test_unassigned_block_fails_and_edges_pass():
    block = " ".join(f"G{number}" for number in range(3203, 3303))
    findings = check_strongs(block, "t.md")
    errors = [finding for finding in findings if finding.severity == "error"]
    assert {finding.ref for finding in errors} == {f"G{number}" for number in range(3203, 3303)}
    assert {finding.code for finding in errors} == {"SV304"}
    assert not any(finding.severity == "info" for finding in findings)

    edges = check_strongs("G3202 G3303", "t.md")
    assert not any(finding.severity == "error" for finding in edges)


def test_out_of_range_is_still_sv301_not_denylist():
    errors = _strongs_errors("G5625")
    assert len(errors) == 1
    assert errors[0].code == "SV301"
    assert "G1–G5624" in errors[0].message


def test_excluded_and_unassigned_reasons_differ():
    excluded = _strongs_errors("G1400")[0]
    unassigned = _strongs_errors("G2717")[0]
    assert excluded.details["reason"] == "excluded concordance key"
    assert unassigned.details["reason"] == "unassigned Greek Strong's number"


def test_lexicon_extension_cannot_whitelist_denied_number(tmp_path: Path):
    extension = tmp_path / "lexicon.json"
    extension.write_text(
        json.dumps({"G2717": {"lemma": "unused", "transliteration": "unused", "gloss": "unused", "aliases": ["unused"]}}),
        encoding="utf-8",
    )
    lexicon = load_lexicon(extension)
    findings = check_strongs("unused (G2717)", "t.md", lexicon)
    errors = [finding for finding in findings if finding.severity == "error"]
    assert len(errors) == 1
    assert errors[0].code == "SV304"
    assert errors[0].ref == "G2717"
    assert not any(finding.severity == "info" for finding in findings)


def test_denied_strongs_fails_lexical_dimension(tmp_path: Path):
    from scripture_verify.audit import AuditOptions, audit_path

    doc = tmp_path / "denied.md"
    doc.write_text("See G2717 in the margin.\n", encoding="utf-8")
    report = audit_path(doc, AuditOptions(scripture=False, sefaria=False, strongs=True))
    assert any(finding.code == "SV304" and finding.severity == "error" for finding in report.findings)
    assert report.dimensions["lexical_occurrence"] == "fail"


def test_zero_padding_is_normalized_before_range_and_denylist():
    denied = _strongs_errors("G02717")
    assert len(denied) == 1
    assert denied[0].code == "SV304"
    assert denied[0].ref == "G2717"

    padded = check_strongs("H0001", "t.md")
    assert any(finding.ref == "H1" and finding.severity == "info" for finding in padded)
    assert not any(finding.severity == "error" for finding in padded)


@pytest.mark.parametrize("token", ["H0", "H8675", "H08675"])
def test_hebrew_strongs_bounds(token):
    errors = _strongs_errors(token)
    assert len(errors) == 1
    assert errors[0].code == "SV301"
    assert "H1–H8674" in errors[0].message


def test_malformed_strongs_is_sv305():
    errors = _strongs_errors("G3056x")
    assert len(errors) == 1
    assert errors[0].code == "SV305"
    assert errors[0].severity == "error"
    signed = _strongs_errors("G-5")
    assert signed[0].code == "SV305"


def test_bad_extension_suffix(tmp_path: Path):
    path = tmp_path / "lexicon.txt"
    path.write_text("nope", encoding="utf-8")
    try:
        load_lexicon(path)
    except ValueError as exc:
        assert ".json or .csv" in str(exc)
    else:
        raise AssertionError("expected ValueError")
