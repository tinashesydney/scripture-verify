"""Round 5 release fixes: atomic hash, verify gate, exit codes, and config safety."""

from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path

import pytest

from scripture_verify.audit import AuditOptions, audit_path, derive_dimensions
from scripture_verify.cli import EXIT_ERRORS, EXIT_OK, EXIT_USAGE, main
from scripture_verify.config import load_project_config
from scripture_verify.jcs import canonical_dumps
from scripture_verify.mcp_server import handle_tool_call, parse_mcp_message, set_allow_dirs
from scripture_verify.osf import (
    OSF_MAX_BYTES,
    compute_content_hash,
    hash_osf_file,
    load_osf_schema,
    validate_osf_data,
    validate_osf_file,
    verify_osf_data,
    verify_osf_file,
)
from scripture_verify.strongs import (
    GREEK_EXCLUDED_CONCORDANCE_KEYS,
    GREEK_STRONGS_DENYLIST,
    GREEK_UNASSIGNED_NUMBERS,
    check_strongs,
    classify_strongs_identifier,
    structured_strongs_findings,
)

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"
MINIMAL = CONFORMANCE / "valid" / "minimal.json"

STRUCTURAL = (
    "invalid/missing-fields.json",
    "invalid/duplicate-id.json",
    "invalid/dangling-topic-id.json",
    "invalid/nonportable-integer.json",
    "invalid/lone-surrogate.json",
    "invalid/depth-33.json",
    "invalid/empty-source-url.json",
    "invalid/root-id-collision.json",
    "invalid/cross-collection-id.json",
)


def _sha(path: Path) -> tuple[int, str]:
    blob = path.read_bytes()
    return len(blob), hashlib.sha256(blob).hexdigest()


def _minimal() -> dict:
    return json.loads(MINIMAL.read_text(encoding="utf-8"))


def test_structural_exit_codes_agree(capsys):
    for relative in STRUCTURAL:
        path = CONFORMANCE / relative
        for argv in (
            ["osf", "validate", str(path), "--verify-hash", "--fail-on", "never"],
            ["osf", "hash", str(path)],
            ["osf", "verify", str(path), "--offline", "--fail-on", "never"],
            ["osf", "verify", str(path), "--offline", "--strict", "--fail-on", "never"],
        ):
            before = _sha(path)
            assert main(argv) == EXIT_USAGE, argv
            assert _sha(path) == before
            capsys.readouterr()


def test_stale_hash_is_repairable_and_validate_still_exits_3(tmp_path: Path, capsys):
    path = tmp_path / "stale.json"
    study = _minimal()
    study["content_hash"] = "sha256:" + "ab" * 32
    path.write_text(json.dumps(study, indent=2) + "\n", encoding="utf-8")
    assert main(["osf", "validate", str(path), "--verify-hash"]) == EXIT_USAGE
    capsys.readouterr()
    assert main(["osf", "hash", str(path)]) == EXIT_OK
    digest = capsys.readouterr().out.strip()
    assert digest.startswith("sha256:")
    assert main(["osf", "hash", "--write", str(path)]) == EXIT_OK
    capsys.readouterr()
    assert main(["osf", "validate", str(path), "--verify-hash", "--strict"]) == EXIT_OK
    first = path.read_bytes()
    assert main(["osf", "hash", "--write", str(path)]) == EXIT_OK
    assert path.read_bytes() == first


def test_hash_write_refuses_surrogate_and_keeps_the_original(tmp_path: Path, capsys):
    path = tmp_path / "surrogate.json"
    raw = json.dumps(_minimal()).replace(
        '"verifier": "scripture-verify"',
        '"verifier": "scripture-verify", "name": "\\uD800"',
        1,
    )
    path.write_bytes(raw.encode("utf-8"))
    path.chmod(0o600)
    before = _sha(path)
    assert main(["osf", "hash", "--write", str(path)]) == EXIT_USAGE
    assert "SV605" in capsys.readouterr().err
    assert _sha(path) == before
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_hash_write_refuses_integral_floats_outside_the_safe_range(tmp_path: Path):
    for token in ("9007199254740992.0", "1e20", "1.0e20", "-9007199254740992.0"):
        path = tmp_path / f"{token.replace('.', '_')}.json"
        text = MINIMAL.read_text(encoding="utf-8").replace(
            '"language": "en"',
            f'"language": "en", "edge": {token}',
            1,
        )
        path.write_text(text, encoding="utf-8")
        before = path.read_bytes()
        digest, report = hash_osf_file(path, write=True)
        assert digest is None, token
        assert any(finding.code == "SV605" for finding in report.findings), token
        assert path.read_bytes() == before
    safe = _minimal()
    safe["edge"] = 9007199254740991.0
    safe["content_hash"] = compute_content_hash(safe)
    assert not any(
        finding.code == "SV605" and finding.severity == "error"
        for finding in validate_osf_data(safe, verify_hash=True)
    )


def test_hash_write_uses_compact_json_at_the_size_boundary(tmp_path: Path, capsys):
    study = _minimal()

    def encoded(pad: int) -> tuple[bytes, bytes]:
        body = dict(study)
        body["pad"] = "x" * pad
        body.pop("content_hash", None)
        body["content_hash"] = compute_content_hash(body)
        pretty = (json.dumps(body, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        compact = (json.dumps(body, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        return pretty, compact

    base_pretty, base_compact = encoded(0)
    delta = len(base_pretty) - len(base_compact)
    assert delta > 20
    pad = OSF_MAX_BYTES - len(base_compact) - 10
    pretty, compact = encoded(pad)
    assert len(compact) <= OSF_MAX_BYTES < len(pretty), (len(compact), len(pretty), delta)
    path = tmp_path / "boundary.json"
    path.write_bytes(compact)
    path.chmod(0o600)
    assert main(["osf", "hash", "--write", str(path)]) == EXIT_OK
    capsys.readouterr()
    written = path.read_bytes()
    assert len(written) <= OSF_MAX_BYTES
    assert len(pretty) > OSF_MAX_BYTES
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert main(["osf", "validate", str(path), "--verify-hash", "--strict"]) == EXIT_OK
    assert main(["osf", "hash", "--write", str(path)]) == EXIT_OK
    assert path.read_bytes() == written

    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"x" * (OSF_MAX_BYTES + 1))
    before = oversized.read_bytes()
    assert main(["osf", "hash", "--write", str(oversized)]) == EXIT_USAGE
    assert "byte limit" in capsys.readouterr().err
    assert oversized.read_bytes() == before


def test_failed_replace_leaves_the_original(tmp_path: Path, monkeypatch):
    path = tmp_path / "study.json"
    path.write_bytes(MINIMAL.read_bytes())
    before = path.read_bytes()

    def boom(*_args, **_kwargs):
        raise OSError("no space")

    monkeypatch.setattr("scripture_verify.osf.os.replace", boom)
    digest, report = hash_osf_file(path, write=True)
    assert digest is None
    assert any("no space" in finding.message for finding in report.findings)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_verify_rejects_broken_json_without_strict(tmp_path: Path, capsys):
    empty = tmp_path / "empty.json"
    empty.write_text("{}\n", encoding="utf-8")
    malformed = tmp_path / "broken.json"
    malformed.write_text("{", encoding="utf-8")
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"title":"a","title":"b"}\n', encoding="utf-8")
    for path in (empty, malformed, duplicate):
        before = path.read_bytes()
        assert main(["osf", "verify", "--offline", str(path)]) == EXIT_USAGE
        assert main(["osf", "verify", "--offline", "--strict", "--fail-on", "never", str(path)]) == EXIT_USAGE
        assert main(["osf", "validate", str(path)]) == EXIT_USAGE
        assert path.read_bytes() == before
        capsys.readouterr()
    report = verify_osf_file(empty, offline=True)
    assert any(finding.code == "SV601" for finding in report.findings)
    assert report.dimensions["permissions_status"] == "not_checked"


def test_verify_does_not_pass_permissions_without_an_assessment():
    report = verify_osf_file(MINIMAL, offline=True)
    assert report.dimensions["reference_exists"] == "pass"
    assert report.dimensions["permissions_status"] == "not_checked"
    assert report.dimensions["quotation_match"] == "not_checked"
    assert any(
        finding.code == "SV608" and finding.details.get("dimension") == "permissions_status"
        for finding in report.findings
    )
    rabbinic = verify_osf_data(
        {"rabbinic_notes": [{"id": "note", "citation": "Chullin 91a"}]},
        offline=True,
    )
    assert rabbinic.dimensions["permissions_status"] == "not_checked"
    assert rabbinic.dimensions["reference_exists"] in {"pass", "fail"}
    assert derive_dimensions([], scripture=False, sefaria=False, strongs=False)["permissions_status"] == "not_checked"


def test_empty_directory_has_no_passing_dimension(tmp_path: Path):
    empty = tmp_path / "empty"
    empty.mkdir()
    report = audit_path(empty, AuditOptions())
    assert set(report.dimensions.values()) == {"not_checked"}
    assert any(finding.code == "SV701" for finding in report.findings)


def test_structured_strongs_cover_range_padding_and_the_denylist():
    assert classify_strongs_identifier("H1").code is None
    assert classify_strongs_identifier("H8674").code is None
    assert classify_strongs_identifier("G1").code is None
    assert classify_strongs_identifier("G5624").code is None
    assert classify_strongs_identifier("H0001").canonical == "H1"
    assert classify_strongs_identifier("G02717").code == "SV304"
    assert classify_strongs_identifier("G02717").canonical == "G2717"
    for token in ("", "G", "G27 17", "G2717x", "HG12", "G" + "1" * 19, "12"):
        assert classify_strongs_identifier(token).code == "SV305", token
        assert structured_strongs_findings(token, "study.json")[0].code == "SV305"
    for token in ("H0", "H8675", "G0", "G5625", "G99999", "G100000", "H123456", "G999999"):
        assert classify_strongs_identifier(token).code == "SV301", token
        assert check_strongs(token, "note.md")[0].code == "SV301"
    for number in GREEK_STRONGS_DENYLIST:
        token = f"G{number}"
        assert classify_strongs_identifier(token).code == "SV304", token
        assert classify_strongs_identifier(f"G{number:05d}").code == "SV304"
    assert GREEK_UNASSIGNED_NUMBERS <= GREEK_STRONGS_DENYLIST
    assert GREEK_EXCLUDED_CONCORDANCE_KEYS <= GREEK_STRONGS_DENYLIST
    gloss = structured_strongs_findings("G3056", "study.json", gloss="covenant")
    assert gloss and gloss[0].code == "SV302"
    assert structured_strongs_findings("G3056", "study.json", gloss="word") == []


def test_osf_verify_fails_an_unrecognized_strongs_field(tmp_path: Path, capsys):
    study = _minimal()
    study["word_studies"] = [
        {
            "id": "logos",
            "title": "Word",
            "relationship_type": "lexical_root",
            "steps": [{"role": "new-testament", "term": "logos", "strong": "G100000", "gloss": "word"}],
        }
    ]
    study["content_hash"] = compute_content_hash(study)
    path = tmp_path / "strong.json"
    path.write_text(json.dumps(study, indent=2) + "\n", encoding="utf-8")
    report = verify_osf_file(path, offline=True)
    assert report.dimensions["lexical_occurrence"] == "fail"
    assert any(finding.code == "SV301" for finding in report.findings)
    assert main(["osf", "verify", "--offline", "--strict", str(path)]) == EXIT_ERRORS
    capsys.readouterr()


def test_optional_url_must_be_omitted_and_format_is_not_a_schema_keyword():
    def walk(node: object) -> None:
        if isinstance(node, dict):
            assert "format" not in node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(load_osf_schema())
    study = _minimal()
    study["ancient_parallels"] = [
        {
            "id": "ap-1",
            "title": "Parallel",
            "citation": "Gilgamesh XI",
            "tradition": "Mesopotamian",
            "summary": "A flood story.",
        }
    ]
    omitted = validate_osf_data(study, verify_hash=False)
    assert not any("source_url" in finding.message for finding in omitted)
    for value in ("", "   ", None):
        broken = json.loads(json.dumps(study))
        broken["ancient_parallels"][0]["source_url"] = value
        findings = validate_osf_data(broken, verify_hash=False)
        matched = [finding for finding in findings if finding.code == "SV601" and "source_url" in finding.message]
        assert matched, value
        if value == "":
            assert "Omit an optional URL" in matched[0].message
    spaced = json.loads(json.dumps(study))
    spaced["ancient_parallels"][0]["source_url"] = "https://example.com/a\u00a0b"
    assert any(
        finding.code == "SV601" and "source_url" in finding.message
        for finding in validate_osf_data(spaced, verify_hash=False)
    )
    allowed = json.loads(json.dumps(study))
    allowed["ancient_parallels"][0]["source_url"] = "https://example.com/path"
    assert not any(
        "source_url" in finding.message for finding in validate_osf_data(allowed, verify_hash=False)
    )
    extension = json.loads(json.dumps(_minimal()))
    extension["notes"] = [{"id": extension["passages"][0]["id"]}]
    assert any(finding.code == "SV604" for finding in validate_osf_data(extension, verify_hash=False))
    root = validate_osf_file(CONFORMANCE / "invalid" / "root-id-collision.json", verify_hash=True)
    cross = validate_osf_file(CONFORMANCE / "invalid" / "cross-collection-id.json", verify_hash=True)
    assert any(finding.code == "SV604" and finding.details.get("id") == "gen-1-1" for finding in root.findings)
    assert any(finding.code == "SV604" for finding in cross.findings)
    assert not any(finding.code == "SV603" for finding in cross.findings)


def test_utf16_key_order_disagrees_with_code_point_order():
    hebrew = "\ufb33"
    phoenician = "\U00010900"
    assert sorted([hebrew, phoenician]) == [hebrew, phoenician]
    canonical = canonical_dumps({hebrew: 1, phoenician: 2})
    assert canonical.index(phoenician) < canonical.index(hebrew)
    vector = next(
        item
        for item in json.loads((CONFORMANCE / "hash-vectors.json").read_text(encoding="utf-8"))["vectors"]
        if item["name"] == "utf16-bmp-astral"
    )
    assert canonical_dumps(vector["value"]) == vector["canonical"] == canonical


def test_project_config_cannot_write_or_weaken_explicit_strict(tmp_path: Path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    study = repo / "study.json"
    study.write_bytes(MINIMAL.read_bytes())
    note = repo / "note.md"
    note.write_text("John 99:1.\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    (repo / ".scripture-verify.toml").write_text(
        'write = true\noutput = "notes#1.json"\n',
        encoding="utf-8",
    )
    before = study.read_bytes()
    assert main(["osf", "hash", str(study)]) == EXIT_USAGE
    assert study.read_bytes() == before
    assert "cannot set" in capsys.readouterr().err
    (repo / ".scripture-verify.toml").write_text(
        'output = "notes#1.json"\nfail_on = "never"\nstrict = "yes"\n',
        encoding="utf-8",
    )
    assert main(["audit", str(note), "--offline", "--no-sefaria", "--no-strongs"]) == EXIT_USAGE
    assert "boolean" in capsys.readouterr().err
    (repo / ".scripture-verify.toml").write_text(
        'output = "notes#1.json"\nfail_on = "never"\nstrict = false\n',
        encoding="utf-8",
    )
    loaded = load_project_config(repo)
    assert loaded["output"] == Path("notes#1.json")
    assert loaded["fail_on"] == "never"
    assert main(
        ["audit", str(note), "--offline", "--strict", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]
    ) == EXIT_ERRORS
    capsys.readouterr()
    assert main(
        ["audit", str(note), "--offline", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]
    ) == EXIT_OK


def test_mcp_and_cli_reject_the_same_duplicate_key(tmp_path: Path):
    duplicate = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"validate_osf_study","arguments":{"study":{"title":"one","title":"two"}}}}'
    with pytest.raises(ValueError, match="Duplicate JSON object key"):
        parse_mcp_message(duplicate)
    valid = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    }
    assert parse_mcp_message(json.dumps(valid))["method"] == "tools/list"
    set_allow_dirs([tmp_path])
    path = tmp_path / "duplicate.json"
    path.write_text('{"osf_version":"1.0","osf_version":"1.0"}\n', encoding="utf-8")
    filed = handle_tool_call("validate_osf_study", {"path": str(path)})
    assert filed["valid"] is False
    assert any("Duplicate" in finding["message"] for finding in filed["findings"])
    inline = handle_tool_call("validate_osf_study", {"study": _minimal(), "verify_hash": True})
    assert inline["valid"] is True


def test_release_workflow_build_job_is_read_only():
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "actions: write" not in release
    assert "workflow_dispatch" in release
    assert "github.event_name == 'workflow_dispatch'" in release
    assert "persist-credentials: false" in release
    assert "id-token: write" in release
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "persist-credentials: false" in ci
    assert 'version: "3.0.0"' in (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert (ROOT / "CHANGELOG.md").is_file()


def test_sv608_hint_does_not_copy_unchecked_dimensions():
    from scripture_verify.diagnostics import DIAGNOSTICS

    hint = DIAGNOSTICS["SV608"].fix_hint
    assert "not_checked" in hint
    assert "copy the derived dimensions" not in hint
    assert "global" in DIAGNOSTICS["SV604"].help_text
    assert "collection" in DIAGNOSTICS["SV603"].help_text
