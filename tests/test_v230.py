"""v2.3.0: SV504 advisory, RFC 8785, SARIF, MCP, OSIS/USFM, lockfile, and exit codes."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from scripture_verify.canon import BOOKS, USFM_CODE
from scripture_verify.cli import EXIT_ERRORS, EXIT_OK, EXIT_USAGE, EXIT_WARNINGS, main
from scripture_verify.compliance import check_compliance
from scripture_verify.jcs import JcsError, canonical_dumps
from scripture_verify.mcp_server import (
    MAX_OSF_BYTES,
    handle_jsonrpc_message,
    handle_tool_call,
    resolve_osf_path,
    set_allow_dirs,
)
from scripture_verify.osf import compute_content_hash, validate_osf_data, validate_osf_file
from scripture_verify.scripture import find_scripture_refs
from scripture_verify.version import __version__

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"


def test_version_files_match():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    py_version = re.search(r'(?m)^version = "([^"]+)"', pyproject)
    assert py_version is not None
    package = (ROOT / "scripture_verify" / "version.py").read_text(encoding="utf-8")
    pkg_version = re.search(r'__version__ = "([^"]+)"', package)
    assert pkg_version is not None
    init_text = (ROOT / "scripture_verify" / "__init__.py").read_text(encoding="utf-8")
    init_version = re.search(r"Version (\d+\.\d+\.\d+)", init_text)
    assert init_version is not None
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    cite_version = re.search(r'(?m)^version: "([^"]+)"', citation)
    assert cite_version is not None
    versions = {
        py_version.group(1),
        pkg_version.group(1),
        init_version.group(1),
        server["version"],
        server["packages"][0]["version"],
        cite_version.group(1),
        __version__,
    }
    assert versions == {"2.4.0"}
    assert 'from scripture_verify.version import __version__' in init_text
    assert "def __getattr__" in init_text
    assert "from scripture_verify.sefaria import" not in init_text


def test_sv504_is_advisory_under_strict_and_respected_by_fail_on(tmp_path: Path, capsys):
    doc = tmp_path / "clean.md"
    doc.write_text(
        'John 3:16 "For God so loved the world." '
        "A short original note stays under the quotation ceiling. "
        "Scripture quotations are from the ESV Bible. Copyright © 2001 by Crossway. Used by permission.\n",
        encoding="utf-8",
    )
    strict = main(
        ["audit", str(doc), "--offline", "--profile", "crossway-esv-2025", "--strict", "--format", "json", "--no-cache"]
    )
    assert strict == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert any(item["code"] == "SV504" and item["severity"] == "warning" for item in payload["findings"])

    warned = main(
        [
            "audit",
            str(doc),
            "--offline",
            "--profile",
            "crossway-esv-2025",
            "--fail-on",
            "warning",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert warned == EXIT_WARNINGS
    capsys.readouterr()

    ignored = main(
        [
            "audit",
            str(doc),
            "--offline",
            "--profile",
            "crossway-esv-2025",
            "--strict",
            "--fail-on",
            "error",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert ignored == EXIT_OK
    lockman = check_compliance('John 3:16. Copyright © 2026 by The Lockman Foundation.', "n.md", profile="lockman-nasb")
    assert not any(finding.code == "SV504" for finding in lockman.findings)


def test_usage_errors_exit_3():
    with pytest.raises(SystemExit) as missing:
        main(["audit"])
    assert missing.value.code == EXIT_USAGE
    with pytest.raises(SystemExit) as unknown:
        main(["not-a-command"])
    assert unknown.value.code == EXIT_USAGE


def test_inline_suppression_and_versification(tmp_path: Path, capsys):
    suppressed = tmp_path / "off.md"
    suppressed.write_text(
        "<!-- scripture-verify: disable=SV103 -->\nJohn 3:16ff.\n",
        encoding="utf-8",
    )
    assert main(["audit", str(suppressed), "--offline", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert not any(item["code"] == "SV103" for item in payload["findings"])

    english = tmp_path / "en.md"
    english.write_text("Malachi 3:24.\n", encoding="utf-8")
    assert main(
        ["audit", str(english), "--offline", "--no-sefaria", "--no-strongs", "--versification", "english", "--strict", "--format", "json", "--no-cache"]
    ) == EXIT_ERRORS
    english_report = json.loads(capsys.readouterr().out)
    assert any(item["code"] == "SV101" for item in english_report["findings"])
    assert main(
        ["audit", str(english), "--offline", "--no-sefaria", "--no-strongs", "--versification", "auto", "--strict", "--format", "json", "--no-cache"]
    ) == EXIT_OK


def test_rfc8785_hash_vectors_and_conformance(capsys, tmp_path: Path):
    vectors = json.loads((CONFORMANCE / "hash-vectors.json").read_text(encoding="utf-8"))
    names = {item["name"] for item in vectors["vectors"]}
    assert {"float-32", "neg-zero", "tiny-1e-7", "large-1e16", "numeric-like-keys", "astral-keys", "bundled-minimal-study"} <= names
    for item in vectors["vectors"]:
        canonical = canonical_dumps(item["value"])
        assert canonical == item["canonical"]
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        assert digest == item["sha256"]
    assert canonical_dumps({"n": 32.0}) == '{"n":32}'
    assert canonical_dumps({"n": -0.0}) == '{"n":0}'
    assert canonical_dumps({"n": 1e-7}) == '{"n":1e-7}'
    assert canonical_dumps({"n": 1e16}) == '{"n":10000000000000000}'
    with pytest.raises(JcsError):
        canonical_dumps({"n": 2**53})
    with pytest.raises(JcsError):
        canonical_dumps("\ud800")

    for path in sorted((CONFORMANCE / "valid").glob("*.json")):
        report = validate_osf_file(path, verify_hash=True)
        assert report.error_count == 0, (path.name, [finding.message for finding in report.findings])

    expected = {
        "duplicate-id.json": "SV604",
        "dangling-topic-id.json": "SV603",
        "nonportable-integer.json": "SV605",
        "lone-surrogate.json": "SV605",
        "missing-fields.json": "SV601",
    }
    for name, code in expected.items():
        report = validate_osf_file(CONFORMANCE / "invalid" / name, verify_hash=True)
        assert any(finding.code == code and finding.severity == "error" for finding in report.findings), name

    legacy = validate_osf_file(CONFORMANCE / "invalid" / "legacy-hash.json", verify_hash=True)
    assert any(finding.code == "SV606" and finding.severity == "warning" for finding in legacy.findings)
    assert not any(finding.code == "SV602" for finding in legacy.findings)
    assert "scripture-verify osf hash --write" in " ".join(finding.message for finding in legacy.findings)

    minimal = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    first = tmp_path / "one.json"
    second = tmp_path / "two.json"
    first.write_text(json.dumps(minimal), encoding="utf-8")
    broken = dict(minimal)
    broken["title"] = "Changed"
    second.write_text(json.dumps(broken), encoding="utf-8")
    assert main(["osf", "validate", str(first), str(second), "--verify-hash", "--format", "json"]) == EXIT_USAGE
    combined = json.loads(capsys.readouterr().out)
    assert combined["files"] == [str(first), str(second)]
    assert any(item["code"] == "SV602" for item in combined["findings"])


def test_jsonschema_missing_fails_closed(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def blocked(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "jsonschema":
            raise ImportError("jsonschema missing")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked)
    study = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    findings = validate_osf_data(study, verify_hash=False)
    assert any(finding.code == "SV601" and "fails closed" in finding.message for finding in findings)
    assert all(finding.severity == "error" for finding in findings if finding.code == "SV601")


def test_osis_usfm_round_trip_all_protocanonical_books(tmp_path: Path, capsys):
    proto = [book for book in BOOKS if book.testament in {"ot", "nt"}]
    assert len(proto) == 66
    assert len(USFM_CODE) == 66
    assert {book.usfm for book in proto} == set(USFM_CODE.values())
    lines = []
    for book in proto:
        lines.append(f"{book.name} 1:1")
        parsed = find_scripture_refs(f"{book.usfm} 1:1")
        assert len(parsed) == 1
        assert parsed[0].valid
        assert parsed[0].book == book.name
        assert parsed[0].to_usfm() == f"{book.usfm} 1:1"
        assert parsed[0].to_osis() == f"{book.osis}.1.1"
    sample = tmp_path / "refs.md"
    sample.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert main(["refs", str(sample), "--format", "usfm"]) == EXIT_OK
    rendered = capsys.readouterr().out.strip().splitlines()
    assert rendered[0] == "GEN 1:1"
    assert rendered[-1] == "REV 1:1"
    assert len(rendered) == 66
    assert main(["refs", str(sample), "--format", "osis"]) == EXIT_OK
    osis = capsys.readouterr().out.strip().splitlines()
    assert osis[0] == "Gen.1.1"
    assert osis[3] == "Num.1.1"


def test_sarif_210_structure(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "study.md").write_text("Check John 3:99 and H99999 and H2617.\n", encoding="utf-8")
    assert main(["audit", "study.md", "--offline", "--no-sefaria", "--strict", "--format", "sarif", "--no-cache", "--output", "out.sarif"]) == EXIT_ERRORS
    assert capsys.readouterr().out == ""
    sarif = json.loads((tmp_path / "out.sarif").read_text(encoding="utf-8"))
    run = sarif["runs"][0]
    rule = next(item for item in run["tool"]["driver"]["rules"] if item["id"] == "SV101")
    assert rule["fullDescription"]["text"]
    assert rule["help"]["text"]
    assert "%SRCROOT%" in run["originalUriBaseIds"]
    results = run["results"]
    assert results
    assert all(item["level"] != "note" for item in results)
    sv101 = next(item for item in results if item["ruleId"] == "SV101")
    location = sv101["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "study.md"
    assert location["artifactLocation"]["uriBaseId"] == "%SRCROOT%"
    assert location["region"]["startColumn"] >= 1
    assert run["columnKind"] == "unicodeCodePoints"
    assert re.fullmatch(r"[0-9a-f]{64}", sv101["partialFingerprints"]["scriptureVerify/v1"])
    verbose = main(["audit", "study.md", "--offline", "--no-sefaria", "--format", "sarif", "--verbose", "--no-cache"])
    assert verbose == EXIT_OK
    verbose_sarif = json.loads(capsys.readouterr().out)
    assert any(item["level"] == "note" for item in verbose_sarif["runs"][0]["results"])


def test_mcp_structured_content_and_path_restriction(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("scripture_verify.mcp_server._ALLOW_DIRS", None)
    response = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "lookup_sefaria_cached", "arguments": {"ref": "Berakhot 2a"}},
        }
    )
    assert response is not None
    assert response["result"]["isError"] is False
    assert response["result"]["structuredContent"]["canonical"] == "Berakhot 2a"
    assert json.loads(response["result"]["content"][0]["text"])["canonical"] == "Berakhot 2a"
    listed = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 8, "method": "tools/list"})
    assert listed is not None
    assert all("outputSchema" in tool for tool in listed["result"]["tools"])
    unknown = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "missing_tool", "arguments": {}}}
    )
    assert unknown is not None
    assert unknown["error"]["code"] == -32602

    outside = tmp_path / "study.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="allowed"):
        resolve_osf_path(str(outside), roots=[Path.cwd()])
    text_file = tmp_path / "notes.txt"
    text_file.write_text("{}", encoding="utf-8")
    set_allow_dirs([tmp_path])
    with pytest.raises(ValueError, match=r"\.json"):
        handle_tool_call("validate_osf_study", {"path": str(text_file)})
    big = tmp_path / "big.json"
    big.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("scripture_verify.mcp_server.MAX_OSF_BYTES", 1)
    with pytest.raises(ValueError, match="5 MB"):
        handle_tool_call("validate_osf_study", {"path": str(big)})
    assert MAX_OSF_BYTES == 5_000_000
    monkeypatch.setattr("scripture_verify.mcp_server.MAX_OSF_BYTES", MAX_OSF_BYTES)
    allowed = tmp_path / "ok.json"
    allowed.write_text((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"), encoding="utf-8")
    result = handle_tool_call("validate_osf_study", {"path": str(allowed), "verify_hash": True})
    assert result["valid"] is True


def test_offline_lockfile_emits_sv404(tmp_path: Path, capsys):
    doc = tmp_path / "notes.md"
    doc.write_text("See Chullin 91a and Shabbat 31a.\n", encoding="utf-8")
    lock = tmp_path / "sefaria.lock.json"
    assert main(["sefaria", "lock", str(doc), "-o", str(lock), "--offline"]) == EXIT_OK
    payload = json.loads(lock.read_text(encoding="utf-8"))
    assert "chullin 91a" in payload["entries"]
    assert "shabbat 31a" in payload["entries"]
    del payload["entries"]["shabbat 31a"]
    lock.write_text(json.dumps(payload), encoding="utf-8")
    code = main(
        ["audit", str(doc), "--offline", "--lock", str(lock), "--strict", "--no-strongs", "--format", "json", "--no-cache"]
    )
    assert code == EXIT_WARNINGS
    report = json.loads(capsys.readouterr().out)
    misses = [item for item in report["findings"] if item["code"] == "SV404"]
    assert misses
    assert "scripture-verify sefaria lock PATHS -o sefaria.lock.json" in misses[0]["message"]
    assert not any(item["code"] == "SV404" and "Chullin" in item["message"] for item in report["findings"])


def test_doctor_and_action_contract():
    assert main(["doctor", "--format", "json"]) == EXIT_OK
    action = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "github/codeql-action/upload-sarif@v4" in action
    assert "pip install --upgrade scripture-verify" not in action
    assert "GITHUB_ACTION_PATH" in action
    assert "--output" in action
    script = action.split("run: |", 1)[1]
    body: list[str] = []
    for line in script.splitlines():
        if line.startswith("    - "):
            break
        body.append(line)
    assert body
    assert not any("${{ inputs." in line for line in body)
    assert not any("${{ github." in line for line in body)
    assert "audit --" in "\n".join(body)
    assert 'case "$INPUT_FORMAT"' in "\n".join(body)
    assert "lockman-nasb" in "\n".join(body)
    assert (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8").startswith("name: CI\n")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in ci
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "twine check" in release
    assert "id-token: write" in release
    assert 'types_or: [markdown, plain-text]' in (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "<!-- mcp-name: io.github.tinashesydney/scripture-verify -->" in readme
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert server["packages"][0]["packageArguments"][0]["value"] == "mcp"


def test_content_hash_matches_vector_for_study_without_evidence():
    minimal = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    assert minimal["content_hash"] == compute_content_hash(minimal)
    bundled = next(
        item
        for item in json.loads((CONFORMANCE / "hash-vectors.json").read_text(encoding="utf-8"))["vectors"]
        if item["name"] == "bundled-minimal-study"
    )
    assert canonical_dumps({key: value for key, value in minimal.items() if key not in {"content_hash", "evidence"}}) == bundled["canonical"]
