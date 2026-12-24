# Agent guide for scripture-verify

This repository is a deterministic, read-only linter for Scripture citations, dated publisher quotation profiles, rabbinic references, Strong's numbers, and Open Study Format (OSF v1) studies. AI coding agents, including Grok Build, should treat `scripture-verify` as a verification oracle while authoring studies and as a CI gate before merge.

Do not invent citation results. Run the CLI or the MCP tools and use the returned diagnostic codes, dimensions, and exit status.

## Install

Python 3.10 or newer.

```bash
python -m pip install -e ".[dev]"
```

Until the package is published on PyPI:

```bash
pip install "git+https://github.com/tinashesydney/scripture-verify.git"
```

The console scripts declared in `pyproject.toml` are:

- `scripture-verify` → `scripture_verify.cli:main`
- `scripture-verify-mcp` → `scripture_verify.mcp_server:main`

Prefer `scripture-verify mcp` for agent hosts. That subcommand accepts `--allow-dir` and `--allow-network`. `scripture-verify-mcp` starts the same stdio loop and does not parse those flags.

## Grok Build

This repo ships a project-scoped server in [`.grok/config.toml`](.grok/config.toml):

```toml
[mcp_servers.scripture-verify]
command = "scripture-verify"
args = ["mcp", "--allow-dir", "."]
enabled = true
```

`scripture-verify` must be on `PATH`. After install, confirm the server with:

```bash
grok mcp doctor scripture-verify
```

Keep verification offline unless a task explicitly needs live Sefaria. Pass `--allow-network` only when `verify_references` should be allowed to leave the bundled snapshot (`offline: false`).

## Four read-only MCP tools

All four tools are read-only (`readOnlyHint: true`, `destructiveHint: false`). They never rewrite manuscripts or OSF files.

| Tool | Use during authoring | Required arguments |
| --- | --- | --- |
| `verify_references` | After drafting or editing Markdown/plain-text study notes. Checks Scripture citations, Hebrew/English versification, Strong's numbers, and rabbinic citations. Optional `profile` and `offline` (default `true`). | `text` |
| `check_publisher_compliance` | Before claiming a translation is within a publisher's gratis-use limits. Profiles: `lockman-nasb`, `crossway-esv-2025`, `biblica-niv`, `tyndale-nlt`, `thomas-nelson-nkjv`. | `text`, `profile` |
| `validate_osf_study` | After writing or exporting an OSF v1 JSON study. Pass exactly one of inline `study` or a `.json` `path` under `--allow-dir`. Set `verify_hash: true` when a `content_hash` is present. | exactly one of `study` or `path` |
| `lookup_sefaria_cached` | When a rabbinic citation needs a snapshot lookup without a network call. Example refs: `Chullin 91a`, `Pirkei Avot 1:1`. | `ref` |

`validate_osf_study.path` must be a `.json` file of at most 5,000,000 bytes inside an allowed directory (default: the process working directory).

A typical authoring loop:

1. Draft or revise the study.
2. Call `verify_references` on the manuscript text.
3. Call `check_publisher_compliance` when a copyrighted translation is quoted.
4. Call `lookup_sefaria_cached` for rabbinic refs that need a canonical form or snippet.
5. If the work product is OSF JSON, call `validate_osf_study` with `verify_hash: true`.
6. Fix every error (`SV101` and other error-severity codes). Treat warnings as review items unless CI uses `--fail-on warning`.

Never report a study as verified from a single boolean. Read the separate dimensions: `reference_exists`, `quotation_match`, `lexical_occurrence`, `permissions_status`, and `source_availability`.

## CLI verification in CI

The sample files are the contract:

- `examples/clean-note.md` must pass `scripture-verify audit … --offline --strict`
- `examples/sample-study.md` must fail `--strict` (exit 1)

Recommended CI commands:

```bash
scripture-verify audit examples/clean-note.md --offline --strict
scripture-verify osf validate osf/v1/conformance/valid/minimal.json --verify-hash
scripture-verify doctor
pytest
```

For a manuscript under review:

```bash
scripture-verify audit study.md --offline --profile crossway-esv-2025 --strict --format sarif
```

Exit codes:

| Code | Meaning |
| --- | --- |
| `0` | Pass. Advisory `SV504` alone does not fail `--strict`. |
| `1` | Verification errors (`--strict`, or `--fail-on error` / `warning`) |
| `2` | Warnings under `--strict`, excluding advisory `SV504` |
| `3` | Usage error, unreadable input, or OSF structural error |
| `4` | External source unavailable under `--strict` |

Use `--offline` in CI so results stay deterministic. Lock Sefaria citations with `scripture-verify sefaria lock` when a workflow must fail closed on snapshot misses.

## What agents should not do

- Do not add network calls, write tools, or file mutation to the MCP server. The published surface is read-only.
- Do not weaken `--strict`, skip `--offline` in CI, or treat `SV504` as a hard failure unless `--fail-on warning` is set.
- Do not copy ShareAlike lexicon prose into this MIT tree.
- Do not fabricate CLI or MCP output in docs, demos, or pull-request descriptions. Run the commands.

See [README.md](README.md) for install notes, publisher profiles, and the MCP Registry metadata in [server.json](server.json).
