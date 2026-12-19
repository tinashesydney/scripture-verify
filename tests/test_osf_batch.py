"""Order-independent OSF batch dimensions, per-file JSON, and exit codes."""

from __future__ import annotations

import json
import re
from itertools import permutations
from pathlib import Path

from scripture_verify.cli import EXIT_OK, EXIT_USAGE, EXIT_WARNINGS, main
from scripture_verify.osf import compute_content_hash

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"
_DIM_RE = re.compile(
    r"(reference_exists|quotation_match|lexical_occurrence|permissions_status|source_availability)=([a-z_]+)"
)

_DIMENSIONS = {
    "batch-a": {
        "reference_exists": "pass",
        "quotation_match": "pass",
        "lexical_occurrence": "pass",
        "permissions_status": "pass",
        "source_availability": "available",
    },
    "batch-b": {
        "reference_exists": "fail",
        "quotation_match": "not_checked",
        "lexical_occurrence": "warn",
        "permissions_status": "warn",
        "source_availability": "offline_snapshot",
    },
    "batch-c": {
        "reference_exists": "warn",
        "quotation_match": "fail",
        "lexical_occurrence": "not_checked",
        "permissions_status": "pass",
        "source_availability": "unavailable",
    },
}

_AGGREGATE = {
    "reference_exists": "fail",
    "quotation_match": "fail",
    "lexical_occurrence": "warn",
    "permissions_status": "warn",
    "source_availability": "unavailable",
}
_VERIFIED = {
    "reference_exists": "not_checked",
    "quotation_match": "not_checked",
    "lexical_occurrence": "not_checked",
    "permissions_status": "not_checked",
    "source_availability": "not_checked",
}


def _write_study(directory: Path, doc_id: str) -> Path:
    data = {
        "osf_version": "1.0",
        "id": doc_id,
        "title": "Batch study",
        "language": "en",
        "sources": [
            {"id": "nasb", "label": "NASB 2020", "type": "scripture", "license": "Permission"}
        ],
        "evidence": {
            "verifier": "scripture-verify",
            "verifier_version": "2.4.0",
            "dimensions": _DIMENSIONS[doc_id],
        },
        "rights": {
            "scripture_translation": "NASB 2020",
            "publisher_profile": "lockman-nasb",
            "copyright_notice": "Scripture quotations taken from the NASB. Copyright by The Lockman Foundation.",
            "license": "MIT",
        },
        "passages": [
            {"id": "gen-1-1", "reference": "Genesis 1:1", "book": "Genesis", "text": "In the beginning."}
        ],
        "word_studies": [],
        "rabbinic_notes": [],
    }
    data["content_hash"] = compute_content_hash(data)
    path = directory / f"{doc_id}.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _dimensions_from(fmt: str, text: str) -> dict[str, str]:
    if fmt == "json":
        return json.loads(text)["dimensions"]
    if fmt == "sarif":
        payload = json.loads(text)
        assert payload["runs"][0]["columnKind"] == "unicodeCodePoints"
        return payload["runs"][0]["properties"]["dimensions"]
    found = dict(_DIM_RE.findall(text))
    assert set(found) == set(_AGGREGATE)
    return found


def test_batch_dimensions_and_exit_codes_ignore_order(tmp_path: Path, capsys):
    paths = [_write_study(tmp_path, doc_id) for doc_id in _DIMENSIONS]
    orders = list(permutations(paths))
    assert len(orders) == 6
    for fmt in ("text", "json", "sarif"):
        aggregates = []
        exits = []
        per_file = []
        for order in orders:
            code = main(
                ["osf", "validate", *(str(path) for path in order), "--verify-hash", "--strict", "--format", fmt]
            )
            exits.append(code)
            rendered = capsys.readouterr().out
            aggregates.append(_dimensions_from(fmt, rendered))
            if fmt == "json":
                payload = json.loads(rendered)
                assert payload["attested_dimensions"] == _AGGREGATE
                per_file.append(
                    {
                        item["path"]: item["attested_dimensions"]
                        for item in payload["file_dimensions"]
                    }
                )
                assert [item["path"] for item in payload["file_dimensions"]] == [str(path) for path in order]
                assert all(item["dimensions"] == _VERIFIED for item in payload["file_dimensions"])
        assert set(exits) == {EXIT_OK}
        assert all(item == _VERIFIED for item in aggregates)
        if fmt == "json":
            assert all(item == per_file[0] for item in per_file)
            own = per_file[0]
            assert own[str(paths[0])] == _DIMENSIONS["batch-a"]
            assert own[str(paths[1])] == _DIMENSIONS["batch-b"]
            assert own[str(paths[2])] == _DIMENSIONS["batch-c"]
            assert own[str(paths[0])] != _AGGREGATE


def test_fail_on_and_error_precedence_are_order_independent(tmp_path: Path, capsys):
    paths = [_write_study(tmp_path, doc_id) for doc_id in ("batch-a", "batch-c")]
    for order in permutations(paths):
        never = main(
            [
                "osf",
                "validate",
                *(str(path) for path in order),
                "--verify-hash",
                "--strict",
                "--fail-on",
                "never",
                "--format",
                "json",
            ]
        )
        assert never == EXIT_OK
        payload = json.loads(capsys.readouterr().out)
        assert payload["dimensions"]["source_availability"] == "not_checked"
        assert payload["attested_dimensions"]["source_availability"] == "unavailable"
        # A file-claimed unavailable source is not the verifier's dimension, so it does not exit 4.
        strict_error = main(
            [
                "osf",
                "validate",
                *(str(path) for path in order),
                "--verify-hash",
                "--strict",
                "--fail-on",
                "error",
                "--format",
                "json",
            ]
        )
        assert strict_error == EXIT_OK
        capsys.readouterr()
    # --fail-on error without --strict does not treat source unavailability as a failure.
    assert main(
        ["osf", "validate", str(paths[1]), "--verify-hash", "--fail-on", "error", "--format", "text"]
    ) == EXIT_OK
    capsys.readouterr()

    legacy = CONFORMANCE / "invalid" / "legacy-hash.json"
    minimal = CONFORMANCE / "valid" / "minimal.json"
    for order in ((legacy, minimal), (minimal, legacy)):
        warned = main(
            ["osf", "validate", *(str(path) for path in order), "--verify-hash", "--strict", "--format", "json"]
        )
        assert warned == EXIT_WARNINGS
        capsys.readouterr()
        ignored = main(
            [
                "osf",
                "validate",
                *(str(path) for path in order),
                "--verify-hash",
                "--fail-on",
                "error",
                "--format",
                "json",
            ]
        )
        assert ignored == EXIT_OK
        capsys.readouterr()

    broken = tmp_path / "broken.json"
    broken.write_text("{}\n", encoding="utf-8")
    valid = paths[0]
    for order in ((broken, valid), (valid, broken)):
        code = main(
            [
                "osf",
                "validate",
                *(str(path) for path in order),
                "--fail-on",
                "never",
                "--format",
                "json",
            ]
        )
        assert code == EXIT_USAGE
        capsys.readouterr()
