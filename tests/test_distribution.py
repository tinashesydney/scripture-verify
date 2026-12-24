"""Distribution, Grok Build, and MCP Registry contract files."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_grok_project_config_runs_stdio_mcp_entrypoint():
    config = (ROOT / ".grok" / "config.toml").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'scripture-verify = "scripture_verify.cli:main"' in pyproject
    assert "[mcp_servers.scripture-verify]" in config
    assert 'command = "scripture-verify"' in config
    assert 'args = ["mcp", "--allow-dir", "."]' in config


def test_agents_guide_names_the_four_readonly_mcp_tools():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for name in (
        "verify_references",
        "check_publisher_compliance",
        "validate_osf_study",
        "lookup_sefaria_cached",
    ):
        assert name in text
    assert "scripture-verify mcp" in text


def test_readme_embeds_demo_gif_and_registry_marker():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "<!-- mcp-name: io.github.tinashesydney/scripture-verify -->" in readme
    assert "docs/demo.gif" in readme
    gif = ROOT / "docs" / "demo.gif"
    assert gif.is_file()
    assert gif.stat().st_size < 1_500_000


def test_mcp_registry_metadata_matches_package_and_schema_limits():
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert server["name"] == "io.github.tinashesydney/scripture-verify"
    assert server["version"] == "3.0.0"
    assert server["packages"][0]["identifier"] == "scripture-verify"
    assert server["packages"][0]["version"] == "3.0.0"
    assert server["packages"][0]["registryType"] == "pypi"
    assert 1 <= len(server["description"]) <= 100


def test_pypi_trusted_publishing_workflow():
    workflow = (ROOT / ".github" / "workflows" / "publish-pypi.yml").read_text(encoding="utf-8")
    assert "release:" in workflow
    assert "types: [published]" in workflow
    assert "workflow_dispatch" in workflow
    assert "id-token: write" in workflow
    assert "pypa/gh-action-pypi-publish@" in workflow


def test_mcp_registry_oidc_publish_workflow():
    workflow = (ROOT / ".github" / "workflows" / "publish-mcp.yml").read_text(encoding="utf-8")
    assert "release:" in workflow
    assert "types: [published]" in workflow
    assert "workflow_dispatch" in workflow
    assert "permissions:\n  contents: read" in workflow
    assert "id-token: write" in workflow
    assert "persist-credentials: false" in workflow
    assert "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09 # v5.1.0" in workflow
    assert "https://github.com/modelcontextprotocol/registry/releases/download/v1.8.41/mcp-publisher_linux_amd64.tar.gz" in workflow
    assert "19c312e8ca959461cdcd66dd64439a0cbfba0ba0ad546faf9ab2b69d66955821" in workflow
    assert "./mcp-publisher validate server.json" in workflow
    assert "./mcp-publisher login github-oidc" in workflow
    assert "./mcp-publisher publish --skip-existing server.json" in workflow
