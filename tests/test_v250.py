"""v2.5.0: action argv order, OSF portability, dimensions, pins, and hints."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import time
from pathlib import Path

from scripture_verify.audit import AuditOptions, audit_path
from scripture_verify.cli import EXIT_OK, EXIT_WARNINGS, main
from scripture_verify.compliance import check_compliance
from scripture_verify.diagnostics import DIAGNOSTICS
from scripture_verify.jcs import canonical_dumps
from scripture_verify.mcp_server import handle_tool_call
from scripture_verify.models import Finding
from scripture_verify.osf import conformance_record, validate_osf_data, validate_osf_file
from scripture_verify.scripture import find_scripture_refs
from scripture_verify.sefaria import detect_rabbinic
from scripture_verify.suppress import apply_suppressions

ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "osf" / "v1" / "conformance"
EXAMPLES = ROOT / "examples"
_REQUIRED_RECORD = {
    "path",
    "schema_valid",
    "semantic_errors",
    "json_pointers",
    "canonical_sha256",
    "hash_status",
    "integrity_status",
    "outcome",
}


def _action_script() -> str:
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    start = text.index("set -euo pipefail")
    line_start = text.rfind("\n", 0, start) + 1
    lines = []
    for line in text[line_start:].splitlines():
        if line.startswith("    - "):
            break
        lines.append(line[8:] if line.startswith("        ") else line)
    return "\n".join(lines) + "\n"


def _run_action(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    wrapper = bindir / "scripture-verify"
    wrapper.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$SV_ARGV_LOG\"\nexec python3 -m scripture_verify \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "action.sh"
    script.write_text(_action_script(), encoding="utf-8")
    full_env = os.environ.copy()
    full_env.update(env)
    full_env["PATH"] = str(bindir) + os.pathsep + full_env.get("PATH", "")
    full_env["PYTHONPATH"] = str(ROOT) + os.pathsep + full_env.get("PYTHONPATH", "")
    full_env["SV_ARGV_LOG"] = str(tmp_path / "argv.txt")
    return subprocess.run(
        ["bash", str(script)],
        cwd=env.get("SV_CWD", str(ROOT)),
        env=full_env,
        text=True,
        capture_output=True,
        check=False,
    )


def _default_env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    env = {
        "INPUT_PATH": str(EXAMPLES / "clean-note.md"),
        "INPUT_PROFILE": "",
        "INPUT_STRICT": "true",
        "INPUT_OFFLINE": "true",
        "INPUT_FORMAT": "sarif",
        "INPUT_SARIF_FILE": str(tmp_path / "out.sarif"),
        "INPUT_UPLOAD_SARIF": "false",
    }
    env.update(overrides)
    return env


def test_action_sarif_exits_and_keeps_format_before_the_path(tmp_path: Path):
    clean = _run_action(tmp_path, _default_env(tmp_path))
    assert clean.returncode == 0, clean.stderr
    sarif = json.loads((tmp_path / "out.sarif").read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "scripture-verify"
    argv = (tmp_path / "argv.txt").read_text(encoding="utf-8").splitlines()
    assert argv[0] == "audit"
    assert argv.index("--format") < argv.index("--")
    assert argv[-2] == "--"
    assert argv[-1].endswith("clean-note.md")

    sample_env = _default_env(
        tmp_path,
        INPUT_PATH=str(EXAMPLES / "sample-study.md"),
        INPUT_SARIF_FILE=str(tmp_path / "sample.sarif"),
    )
    sample = _run_action(tmp_path, sample_env)
    assert sample.returncode == 1, sample.stderr
    sample_sarif = json.loads((tmp_path / "sample.sarif").read_text(encoding="utf-8"))
    assert sample_sarif["version"] == "2.1.0"
    assert sample_sarif["runs"][0]["results"]


def test_action_audits_a_filename_that_looks_like_a_flag(tmp_path: Path):
    note = (EXAMPLES / "clean-note.md").read_text(encoding="utf-8")
    (tmp_path / "-weird.md").write_text(note, encoding="utf-8")
    env = _default_env(
        tmp_path,
        INPUT_PATH="-weird.md",
        INPUT_FORMAT="json",
        INPUT_SARIF_FILE=str(tmp_path / "unused.sarif"),
        SV_CWD=str(tmp_path),
    )
    result = _run_action(tmp_path, env)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert any(path.endswith("-weird.md") for path in payload["files"])
    argv = (tmp_path / "argv.txt").read_text(encoding="utf-8").splitlines()
    assert argv[-2:] == ["--", "-weird.md"]


def test_third_party_actions_are_pinned_to_commits():
    pattern = re.compile(r"^[ \t]*uses:[ \t]*['\"]?([^'\"#\s]+)")
    files = list((ROOT / ".github" / "workflows").glob("*.yml")) + [ROOT / "action.yml"]
    seen = False
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = pattern.match(line)
            if match is None:
                continue
            uses = match.group(1)
            if uses.startswith("./"):
                continue
            seen = True
            assert re.search(r"@[0-9a-f]{40}$", uses), (path.name, uses)
    assert seen
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: github-actions" in dependabot
    assert "interval: weekly" in dependabot
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in ci


def test_osf_rejects_nonportable_integers_and_keeps_jcs_vector():
    assert canonical_dumps({"n": 1e16}) == '{"n":10000000000000000}'
    minimal = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    for token in ("1e16", "1.0e16", "-1e16", "10000000000000000", "9007199254740992", "1e21"):
        raw = json.dumps(minimal)
        raw = raw[:-1] + f', "n": {token}}}'
        path_findings = validate_osf_data(json.loads(raw), source_text=raw)
        assert any(finding.code == "SV605" for finding in path_findings), token
    boundary = dict(minimal)
    boundary["n"] = 9007199254740991
    assert not any(finding.code == "SV605" and finding.severity == "error" for finding in validate_osf_data(boundary))
    for name in (
        "nonportable-1e16.json",
        "nonportable-neg-1e16.json",
        "nonportable-1e16-decimal.json",
        "nonportable-1e21.json",
        "nonportable-integer.json",
    ):
        report = validate_osf_file(CONFORMANCE / "invalid" / name, verify_hash=True)
        assert any(finding.code == "SV605" for finding in report.findings), name


def test_suppressed_sv101_keeps_observed_failure(tmp_path: Path):
    doc = tmp_path / "off.md"
    doc.write_text("<!-- scripture-verify: disable=SV101 -->\nJohn 99:1\n", encoding="utf-8")
    report = audit_path(
        doc,
        AuditOptions(sefaria=False, strongs=False, offline=True),
    )
    assert report.observed_dimensions is not None
    assert report.effective_dimensions is not None
    assert report.observed_dimensions["reference_exists"] == "fail"
    assert report.effective_dimensions["reference_exists"] == "pass"
    assert report.dimensions["reference_exists"] == "pass"
    counts = report.dimension_counts["reference_exists"]
    assert counts["raw_findings_count"] >= 1
    assert counts["suppressed_findings_count"] >= 1
    assert counts["active_findings_count"] == 0
    assert not any(finding.code == "SV101" for finding in report.findings)
    rendered = json.loads(
        __import__("scripture_verify.report", fromlist=["render_json"]).render_json(report)
    )
    assert rendered["observed_dimensions"]["reference_exists"] == "fail"
    assert rendered["effective_dimensions"]["reference_exists"] == "pass"
    from scripture_verify.report import render_markdown, render_sarif

    sarif = json.loads(render_sarif(report))
    suppressed = [item for item in sarif["runs"][0]["results"] if item.get("suppressions")]
    assert suppressed
    assert suppressed[0]["suppressions"][0]["kind"] == "inSource"
    assert "Observed dimensions" in render_markdown(report)
    assert main(["audit", str(doc), "--offline", "--no-sefaria", "--no-strongs", "--strict", "--no-cache"]) == EXIT_OK


def test_lock_miss_does_not_claim_offline_snapshot(tmp_path: Path, capsys):
    doc = tmp_path / "notes.md"
    doc.write_text("See Shabbat 31a.\n", encoding="utf-8")
    lock = tmp_path / "sefaria.lock.json"
    lock.write_text(json.dumps({"version": 1, "entries": {}}), encoding="utf-8")
    code = main(
        [
            "audit",
            str(doc),
            "--offline",
            "--lock",
            str(lock),
            "--strict",
            "--no-strongs",
            "--format",
            "json",
            "--no-cache",
        ]
    )
    assert code == EXIT_WARNINGS
    report = json.loads(capsys.readouterr().out)
    assert any(item["code"] == "SV404" for item in report["findings"])
    assert report["dimensions"]["source_availability"] == "not_checked"
    assert report["observed_dimensions"]["source_availability"] == "not_checked"
    quiet = tmp_path / "quiet.md"
    quiet.write_text("John 1:1. Public domain.\n", encoding="utf-8")
    assert main(
        ["audit", str(quiet), "--offline", "--strict", "--format", "json", "--no-cache"]
    ) == EXIT_OK
    quiet_report = json.loads(capsys.readouterr().out)
    assert quiet_report["dimensions"]["source_availability"] == "not_checked"


def test_explain_and_fix_hints(capsys):
    for rule in DIAGNOSTICS.values():
        assert rule.fix_hint.strip(), rule.code
    assert main(["explain", "sv101"]) == EXIT_OK
    text = capsys.readouterr().out
    assert "SV101" in text
    assert "Fix:" in text
    assert main(["explain", "SV607", "--format", "json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["fix_hint"]
    assert main(["explain", "SV999"]) == EXIT_WARNINGS
    assert main(["explain", "not-a-code"]) == EXIT_WARNINGS


def test_project_config_is_overridden_by_cli_flags(tmp_path: Path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    nested = repo / "notes"
    nested.mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / "pyproject.toml").write_text(
        "[tool.scripture-verify]\noffline = true\nstrict = true\nprofile = \"lockman-nasb\"\n",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        "[tool.scripture-verify]\nprofile = \"crossway-esv-2025\"\n",
        encoding="utf-8",
    )
    doc = nested / "note.md"
    doc.write_text("John 99:1. Copyright © 2026 by The Lockman Foundation.\n", encoding="utf-8")
    monkeypatch.chdir(nested)
    assert main(["audit", "note.md", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]) == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["summary"]["errors"] >= 1
    assert main(
        ["audit", "note.md", "--no-strict", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]
    ) == EXIT_OK
    capsys.readouterr()
    (repo / ".scripture-verify.toml").write_text(
        "offline = true\nstrict = false\nprofile = \"tyndale-nlt\"\n",
        encoding="utf-8",
    )
    clean = nested / "clean.md"
    clean.write_text(
        "John 3:16. Scripture quotations are from the Holy Bible, New Living Translation. "
        "Copyright © 1996 by Tyndale House Foundation. Used by permission.\n",
        encoding="utf-8",
    )
    assert main(
        ["audit", "clean.md", "--no-sefaria", "--no-strongs", "--format", "json", "--no-cache"]
    ) == EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert report["compliance"][0]["profile"]["id"] == "tyndale-nlt"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert main(["audit", "clean.md", "--offline", "--no-sefaria", "--no-strongs"]) == EXIT_OK
    assert not (tmp_path / "xdg" / "scripture-verify" / "cache.json").exists()


def test_mcp_evidence_shapes_return_sv601():
    minimal = json.loads((CONFORMANCE / "valid" / "minimal.json").read_text(encoding="utf-8"))
    for evidence in (None, [], "x"):
        study = dict(minimal)
        study["evidence"] = evidence
        result = handle_tool_call("validate_osf_study", {"study": study})
        assert result["valid"] is False
        assert any(finding["code"] == "SV601" for finding in result["findings"])
        assert "fix_hint" in result["findings"][0]


def test_conformance_expected_matches_the_validator():
    payload = json.loads((CONFORMANCE / "expected.json").read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) >= 25
    paths = [item["path"] for item in cases]
    assert len(paths) == len(set(paths))
    fixtures = sorted(
        f"{folder}/{path.name}"
        for folder in ("valid", "invalid")
        for path in (CONFORMANCE / folder).glob("*.json")
    )
    assert len(fixtures) >= 15
    listed = {item["path"] for item in cases}
    assert set(fixtures) <= listed
    vectors = json.loads((CONFORMANCE / "hash-vectors.json").read_text(encoding="utf-8"))["vectors"]
    assert len(vectors) == 8
    for vector in vectors:
        assert f"hash-vectors.json#{vector['name']}" in listed
    for case in cases:
        assert _REQUIRED_RECORD <= set(case)
        if case["path"].startswith("hash-vectors.json#"):
            name = case["path"].split("#", 1)[1]
            vector = next(item for item in vectors if item["name"] == name)
            assert canonical_dumps(vector["value"]) == vector["canonical"]
            assert case["canonical_sha256"] == vector["sha256"]
            assert case["hash_status"] == "jcs"
            assert case["outcome"] == "pass"
            continue
        fresh = conformance_record(CONFORMANCE / case["path"], root=CONFORMANCE)
        assert fresh == case
    packaged = ROOT / "scripture_verify" / "data" / "osf_v1" / "schema.json"
    legacy = ROOT / "scripture_verify" / "data" / "osf_v1_schema.json"
    spec = ROOT / "osf" / "v1" / "schema.json"
    assert packaged.read_bytes() == spec.read_bytes() == legacy.read_bytes()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'osf/v1/conformance" = "scripture_verify/data/osf_v1/conformance"' in pyproject
    schema = json.loads(spec.read_text(encoding="utf-8"))
    assert schema["properties"]["passages"]["maxItems"] >= 5000
    assert schema["properties"]["passages"]["items"]["properties"]["text"]["maxLength"] >= 65536
    assert schema["properties"]["id"]["maxLength"] >= 256
    assert schema["properties"]["content_hash"]["pattern"] == r"^(sha256:)?[0-9a-f]{64}$"
    assert "additionalProperties" not in json.dumps(schema)


def test_scans_stay_linear_on_pathological_input():
    def sample(count: int) -> str:
        unit = (
            "<!-- scripture-verify: disable=SV103 -->\n"
            'John 3:16ff "alpha beta" Chullin 91a. Rashi on Genesis 1:1.\n'
        )
        return unit * count

    def exercise(text: str) -> None:
        find_scripture_refs(text)
        detect_rabbinic(text)
        check_compliance(text, "bulk.md")
        apply_suppressions(
            [Finding(verifier="scripture", severity="warning", message="open", code="SV103", line=index) for index in range(1, 30)],
            text,
        )

    small = sample(80)
    large = sample(160)
    small_refs = find_scripture_refs(small)
    large_refs = find_scripture_refs(large)
    small_rabbinic = detect_rabbinic(small)
    large_rabbinic = detect_rabbinic(large)
    small_report = check_compliance(small, "bulk.md")
    large_report = check_compliance(large, "bulk.md")
    assert len(small_refs) == 160
    assert len(large_refs) == 2 * len(small_refs)
    assert len(small_rabbinic) == 160
    assert len(large_rabbinic) == 2 * len(small_rabbinic)
    assert small_report.citation_count == 160
    assert large_report.citation_count == 2 * small_report.citation_count

    pathological = sample(1200)
    assert len(pathological) >= 100_000
    started = time.perf_counter()
    exercise(pathological)
    elapsed = time.perf_counter() - started
    assert len(find_scripture_refs(pathological)) == 2400
    assert len(detect_rabbinic(pathological)) == 2400
    assert check_compliance(pathological, "bulk.md").citation_count == 2400
    assert elapsed < 8.0


def test_hebrew_nfc_warns_without_failing_canonical_text():
    nfc = validate_osf_file(CONFORMANCE / "valid" / "hebrew-nfc.json", verify_hash=True)
    assert nfc.error_count == 0
    assert not any(finding.code == "SV607" for finding in nfc.findings)
    nfd = validate_osf_file(CONFORMANCE / "invalid" / "hebrew-nfd.json", verify_hash=True)
    assert nfd.error_count == 0
    assert any(finding.code == "SV607" and finding.severity == "warning" for finding in nfd.findings)
