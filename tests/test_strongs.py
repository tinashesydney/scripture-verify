"""Strong's range checks and the bundled lexicon."""

import json
from pathlib import Path

from scripture_verify.strongs import check_strongs, load_lexicon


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


def test_bad_extension_suffix(tmp_path: Path):
    path = tmp_path / "lexicon.txt"
    path.write_text("nope", encoding="utf-8")
    try:
        load_lexicon(path)
    except ValueError as exc:
        assert ".json or .csv" in str(exc)
    else:
        raise AssertionError("expected ValueError")
