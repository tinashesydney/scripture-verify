"""MCP input schemas and the shared inline/file OSF report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripture_verify.mcp_server import (
    MAX_OSF_BYTES,
    MAX_TEXT_CHARS,
    TOOLS,
    _ANNOTATION_KEYS,
    _INPUT_VALIDATORS,
    handle_jsonrpc_message,
    handle_tool_call,
    set_allow_dirs,
)
from scripture_verify.osf import OSF_MAX_DEPTH

ROOT = Path(__file__).resolve().parents[1]
MINIMAL = json.loads((ROOT / "osf" / "v1" / "conformance" / "valid" / "minimal.json").read_text(encoding="utf-8"))


def _call(name: str, arguments: dict, msg_id: int = 1):
    return handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )


def test_input_schemas_are_compiled_once():
    assert set(_INPUT_VALIDATORS) == {tool["name"] for tool in TOOLS}
    assert MAX_OSF_BYTES == 5_000_000
    assert MAX_TEXT_CHARS == 2_000_000


def test_every_registered_tool_sets_all_four_mcp_annotations():
    from mcp.types import ToolAnnotations

    listed = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert listed is not None
    tools = listed["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "verify_references",
        "check_publisher_compliance",
        "validate_osf_study",
        "lookup_sefaria_cached",
    }
    assert [tool["name"] for tool in tools] == [tool["name"] for tool in TOOLS]
    for tool in tools:
        annotations = tool["annotations"]
        assert set(annotations) == set(_ANNOTATION_KEYS)
        for key in _ANNOTATION_KEYS:
            assert key in annotations
            assert isinstance(annotations[key], bool)
        parsed = (
            ToolAnnotations.model_validate(annotations)
            if hasattr(ToolAnnotations, "model_validate")
            else ToolAnnotations.parse_obj(annotations)
        )
        dumped = (
            parsed.model_dump(by_alias=True, exclude_none=True)
            if hasattr(parsed, "model_dump")
            else parsed.dict(by_alias=True, exclude_none=True)
        )
        for key in _ANNOTATION_KEYS:
            assert dumped[key] is annotations[key]
        assert annotations["readOnlyHint"] is True
        assert annotations["destructiveHint"] is False
        assert annotations["idempotentHint"] is True
    by_name = {tool["name"]: tool["annotations"] for tool in tools}
    assert by_name["verify_references"]["openWorldHint"] is True
    assert by_name["check_publisher_compliance"]["openWorldHint"] is False
    assert by_name["validate_osf_study"]["openWorldHint"] is False
    assert by_name["lookup_sefaria_cached"]["openWorldHint"] is False


def test_schema_and_text_limits_are_jsonrpc_errors():
    missing = _call("verify_references", {})
    assert missing is not None and missing["error"]["code"] == -32602
    wrong_type = _call("verify_references", {"text": 1})
    assert wrong_type is not None and wrong_type["error"]["code"] == -32602
    huge = _call("verify_references", {"text": "a" * (MAX_TEXT_CHARS + 1)})
    assert huge is not None
    assert huge["error"]["code"] == -32602
    assert str(MAX_TEXT_CHARS) in huge["error"]["message"]
    both = _call("validate_osf_study", {"study": MINIMAL, "path": "study.json"})
    assert both is not None and both["error"]["code"] == -32602
    assert "exactly one" in both["error"]["message"]
    neither = _call("validate_osf_study", {})
    assert neither is not None and neither["error"]["code"] == -32602


def test_inline_and_file_osf_reports_match(tmp_path: Path):
    set_allow_dirs([tmp_path])
    path = tmp_path / "study.json"
    path.write_text(json.dumps(MINIMAL), encoding="utf-8")
    inline = handle_tool_call("validate_osf_study", {"study": MINIMAL, "verify_hash": True})
    filed = handle_tool_call("validate_osf_study", {"path": str(path), "verify_hash": True})
    assert set(inline) == set(filed) == {"valid", "error_count", "dimensions", "attested_dimensions", "findings"}
    assert inline["dimensions"] == filed["dimensions"]
    assert set(inline["dimensions"].values()) == {"not_checked"}
    assert inline["attested_dimensions"] == filed["attested_dimensions"]
    assert inline["attested_dimensions"]["source_availability"] == "offline_snapshot"
    assert inline["valid"] is True and filed["valid"] is True
    assert inline["error_count"] == filed["error_count"] == 0

    def normalized(findings):
        return [{**finding, "path": None} for finding in findings]

    assert normalized(inline["findings"]) == normalized(filed["findings"])


def test_nesting_and_byte_budgets_reject_inline_studies(monkeypatch):
    nested: object = {"id": "x"}
    for _ in range(OSF_MAX_DEPTH + 2):
        nested = {"child": nested}
    study = dict(MINIMAL)
    study["notes"] = nested
    response = _call("validate_osf_study", {"study": study})
    assert response is not None and response["error"]["code"] == -32602
    assert "nesting" in response["error"]["message"]
    monkeypatch.setattr("scripture_verify.mcp_server.MAX_OSF_BYTES", 20)
    limited = _call("validate_osf_study", {"study": MINIMAL})
    assert limited is not None and limited["error"]["code"] == -32602
    assert "byte" in limited["error"]["message"]


def test_tool_schema_rejects_unknown_profile():
    with pytest.raises(Exception, match="Invalid arguments"):
        handle_tool_call("check_publisher_compliance", {"text": "John 1:1", "profile": "not-a-profile"})
