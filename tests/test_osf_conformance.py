"""Executable OSF v1 conformance manifest."""

from __future__ import annotations

import json
from pathlib import Path

from scripture_verify.osf import validate_osf_file

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"


def test_manifest_matches_fixture_files_and_outcomes():
    manifest = json.loads((CONFORMANCE / "manifest.json").read_text(encoding="utf-8"))
    listed = [item["path"] for item in manifest["fixtures"]]
    assert listed == sorted(listed)
    found = sorted(
        f"{folder}/{path.name}"
        for folder in ("valid", "invalid")
        for path in (CONFORMANCE / folder).glob("*.json")
    )
    assert listed == found
    pointers = {
        "invalid/wrong-collection-topic.json": ("topics", "/passages/0/topic_id"),
        "invalid/wrong-collection-passage.json": ("passages", "/word_studies/0/passage_ids/0"),
        "invalid/wrong-collection-word.json": ("word_studies", "/passages/0/word_bridge_ids/0"),
        "invalid/wrong-collection-rabbinic.json": ("rabbinic_notes", "/passages/0/rabbinic_ids/0"),
        "invalid/wrong-collection-parallel.json": ("ancient_parallels", "/passages/0/parallel_ids/0"),
        "invalid/wrong-collection-location.json": ("locations", "/passages/0/location_ids/0"),
    }
    for item in manifest["fixtures"]:
        assert {"path", "outcome", "code", "severity"} <= set(item)
        report = validate_osf_file(CONFORMANCE / item["path"], verify_hash=True)
        if item["outcome"] == "pass":
            assert report.error_count == 0
            assert not any(finding.severity == "error" for finding in report.findings)
            continue
        matched = [
            finding
            for finding in report.findings
            if finding.code == item["code"] and finding.severity == item["severity"]
        ]
        assert matched, item["path"]
        if item["outcome"] == "warn":
            assert report.error_count == 0
        else:
            assert item["outcome"] == "fail"
            assert report.error_count > 0
        expected = pointers.get(item["path"])
        if expected is None:
            continue
        collection, pointer = expected
        assert matched[0].details["collection"] == collection
        assert matched[0].details["pointer"] == pointer
        assert pointer in matched[0].message
        assert collection in matched[0].message
