# scripture-verify

<!-- mcp-name: io.github.tinashesydney/scripture-verify -->

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![OSF v1](https://img.shields.io/badge/schema-OSF%20v1-1b5e4a.svg)](osf/v1/schema.json)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20read--only-5b2c6f.svg)](server.json)
[![M8ven Score](https://m8ven.ai/badge/mcp/tinashesydney-scripture-verify-ze3e8u?v=107bda8d2a927b0645cf4c39bb672477)](https://m8ven.ai/mcp/tinashesydney-scripture-verify-ze3e8u?s=readme)

**Deterministic linter for Scripture citations, dated publisher quotation profiles, rabbinic references, Strong's numbers, and Open Study Format (OSF v1) studies.** Think *Ruff or Vale for biblical citations*.

![Terminal demo of an offline scripture-verify audit and MCP tool check](docs/demo.gif)

## Ecosystem (3-Repo Suite)

| Repository | Role |
| --- | --- |
| **[scripture-verify](https://github.com/tinashesydney/scripture-verify)** (this repo) | Core verification engine, **OSF v1 JSON Schema** home, SARIF 2.1.0 linter, GitHub Action, and read-only MCP server |
| **[open-bible-magazine-builder](https://github.com/tinashesydney/open-bible-magazine-builder)** | Compiles Markdown study books to magazine-style A4 PDFs, checks compliance via `scripture-verify`, and exports OSF v1 JSON |
| **[covenant-explorer](https://github.com/tinashesydney/covenant-explorer)** | Interactive web workspace that loads any OSF v1 JSON study (built-in, `?study=<https-url>`, or drag-and-drop) |

## What's New in v3.0.0

- **Safe `osf hash --write`.** The command validates the whole document, including `evidence`, encodes the rewrite, and checks the byte count before it opens the destination. Pretty JSON is used when it fits in 5,000,000 bytes; otherwise the compact form is used. The bytes are written to a temporary sibling and moved into place with the original file mode. A rejected rewrite, including a lone surrogate, a non-portable number, or a failed replace, leaves the original bytes and length unchanged. Repeating a successful rewrite produces the same bytes, and that file passes `osf validate --verify-hash`.
- **`osf verify` uses the same structural gate as `osf validate`.** Missing fields, duplicate keys, malformed JSON, excess depth, dangling references, duplicate ids, non-portable numbers, and a content-hash mismatch are structural failures. They exit 3 even with `--fail-on never`. Citation results stay in the same report and still follow `--strict` and `--fail-on`.
- **One exit code for OSF structure.** `osf validate`, `osf hash`, and `osf verify` exit 3 for `SV601` and `SV603`–`SV605`. `osf hash` exits 0 when it prints a digest, including when the only defect is a stale `content_hash` (`SV602`), because that command exists to compute the replacement. `--fail-on never` does not turn a structural failure or a failed rewrite into success.
- **Evidence dimensions match the check that ran.** Passage parsing does not mark `permissions_status` as `pass`. Publisher permissions stay `not_checked` unless a manuscript compliance check ran. An empty directory produces no passing dimension. `SV608` tells you to lower only the claims this run actually graded.
- **Structured Strong's identifiers.** An OSF `strong` field must match the whole token. `G100000`, `H123456`, `G27 17`, and an empty string fail. Zero-padding and the Greek denylist still apply. The same long digit runs are no longer ignored in prose.
- **Project config cannot rewrite files or weaken an explicit `--strict`.** Values come from standard TOML (`tomllib`, or `tomli` on Python 3.10), so a `#` inside quotes is preserved. Unknown keys and invalid types are rejected. `write` is not a config key.
- **MCP rejects duplicate JSON keys** on the stdio message, including a study submitted inline. File validation already rejected them.
- **Optional URLs are omitted, not empty.** `source_url: ""` remains invalid. A URL containing a Unicode space that JavaScript treats as whitespace is rejected too. OSF v1 does not use JSON Schema `format`, so validation does not depend on `FormatChecker` or `rfc3986-validator`.
- **Identifier namespaces.** `SV604` is one global id namespace, including the study id and extension objects. `SV603` still resolves each reference inside its own collection.
- **RFC 8785 key order.** Object keys sort by UTF-16 code units, so U+10900 sorts before U+FB33. Whole-number floats outside ±(2^53−1), including `9007199254740992.0` and `1e20`, are `SV605`. `-0.0` still serializes as `0`, and the `1e16` JCS vector is unchanged.
- **Release workflow.** A version tag builds and checks the distribution. Publishing runs only from a manual workflow dispatch. The build job's token can read contents and does not receive `actions: write`.

## What's New in v2.5.0

- **GitHub Action argument order.** `action.yml` passes `--format`, `--no-cache`, `--profile`, `--offline`, `--strict`, and `--output` before the path, and puts `--` immediately in front of the path. A file named `-weird.md` is audited as a path, and `--format` is no longer swallowed as a filename.
- **OSF integer portability.** Any integer whose mathematical value is outside ±(2^53−1), including `1e16`, `1.0e16`, `-1e16`, and `10000000000000000`, is `SV605`. RFC 8785 still serializes the `large-1e16` vector; that check stays separate from OSF validation.
- **Observed and effective dimensions.** Suppression is applied after the observed score. A suppressed `SV101` does not turn the observed `reference_exists` dimension into `pass`. `source_availability` stays `not_checked` when nothing was looked up, including an `SV404` lock miss with no snapshot hit. SARIF results carry in-source `suppressions`.
- **OSF conformance.** `osf/v1/conformance/expected.json` records schema, semantic, hash, and integrity results. The schema adds DoS ceilings and `date-time`, `uri`, and SHA-256 patterns without rejecting builder extension fields. Non-NFC strings are warning `SV607`.
- **Fix hints and project config.** Every `SV101`–`SV607` rule has a `fix_hint`. `scripture-verify explain CODE` prints it. `[tool.scripture-verify]` in `pyproject.toml` or `.scripture-verify.toml` supplies defaults that CLI flags override. Third-party Actions are pinned to commit SHAs and Dependabot watches them weekly.
- **`osf verify` and stricter JSON.** `scripture-verify osf verify PATH --offline` checks passage references, Strong's steps, and rabbinic citations, then returns derived dimensions with JSON Pointers. `SV608` warns when `evidence.dimensions` claims a stronger result. A leading UTF-8 BOM is ignored. Duplicate keys in one object are rejected. Schema patterns use ASCII classes and an absolute end anchor, matching Ajv. Unknown or unused inline suppressions are `SV702`. `SV302` warns on a gloss mismatch and is not a success note. `SV601` is only a schema error.

## What's New in v2.4.0

- **Order-independent OSF batches.** `osf validate` reduces each dimension on its own (`fail > warn > not_checked > pass`, and `unavailable > not_checked > offline_snapshot > available` for source availability). JSON keeps each file's dimensions. Exit codes and `--fail-on` keep their existing precedence.
- **Typed OSF references.** `SV603` checks `topic_id` / `topic_ids`, `passage_ids`, `word_bridge_ids`, `rabbinic_ids`, `parallel_ids`, and `location_ids` against their own collections and reports a JSON Pointer. Duplicate ids remain `SV604`.
- **Sefaria and cache hardening.** HTTP 408, 429, and 5xx are `unavailable` and are not cached. `not_found` is cached only for a definitive response. Redirects stay on HTTPS Sefaria hosts, at most three hops, with TLS 1.2+. Response bodies are capped at 2 MiB and 10 seconds. Cache writes are atomic and entries are validated on read.
- **One MCP contract.** Declared input schemas are validated before dispatch. `validate_osf_study` takes exactly one of `study` or `path`, applies the 5,000,000 byte and nesting limits to both, and returns the same report shape, including `dimensions`. Plain-text arguments are capped at 2,000,000 characters with a JSON-RPC error.
- **Unicode quotation accounting.** Word counts follow a UAX #29-style iterator (letters, combining marks, numbers, internal apostrophes, and Hebrew points) for both the quoted share and the manuscript total. Citation association stays at 120 characters and still stops at a blank line.
- **SARIF and the GitHub Action.** Runs set `columnKind` to `unicodeCodePoints` and percent-encode URI path segments. The action passes `--` before the path and rejects values outside the documented enums.

## What's New in v2.3.0

- **`SV504` is an advisory warning again.** Selecting `crossway-esv-2025` or `biblica-niv` (any profile with `ai_requires_license`) emits `SV504`. `--strict` still exits 0 when that advisory is the only warning. `--fail-on warning` fails on it; `--fail-on error` ignores warnings; `--fail-on never` exits 0.
- **RFC 8785 content hashes.** `content_hash` is SHA-256 of the study with `content_hash` and `evidence` removed, serialized as RFC 8785 canonical JSON. `32.0` becomes `32`, `-0.0` becomes `0`, and non-portable integers or lone surrogates are `SV605`. A hash that still matches the pre-2.3.0 serializer is `SV606`, with the fix `scripture-verify osf hash --write PATH`. `osf validate` fails closed when `jsonschema` is missing.
- **OSF lint and conformance.** `SV603` dangling id references, `SV604` duplicate ids, and the kit in `osf/v1/conformance/`.
- **SARIF 2.1.0.** Repository-relative POSIX paths (`uriBaseId: "%SRCROOT%"`), rule `fullDescription` and `help`, columns when the verifier has them, and deterministic `partialFingerprints`. Notes are omitted unless `--verbose`. The GitHub Action installs the pinned action directory, passes inputs through the environment, writes SARIF with `--output`, and uploads with `github/codeql-action/upload-sarif@v4`.
- **MCP.** `scripture-verify mcp` is the stdio server (`uvx scripture-verify mcp`). Tools return `structuredContent` plus an `outputSchema`. Unknown tool names are JSON-RPC `-32602`. `validate_osf_study.path` must be a `.json` file under `--allow-dir` (default: the working directory) and at most 5 MB.
- **CLI.** Usage errors exit 3. `osf validate` accepts multiple files. `--output`, `--versification english|mt|auto`, and `<!-- scripture-verify: disable=SV103 -->`. `refs` prints OSIS, USFM, or JSON for all 66 protocanonical books. `sefaria lock` writes a lockfile; `audit --offline --lock FILE` reports `SV404` when a citation is missing. `doctor` checks the offline toolchain.

## What's New in v2.2.0

- **Numbered-book continuations.** A citation such as `John 3:16; 1 John 4:1` keeps the second book. `John 3:16,18` and `John 3:16; 4:2` still continue inside John. `Song`, `Jon`, and `1 Thes` are recognized. `4 Ezra` is 2 Esdras, not Ezra.
- **One versification resolver.** `english`, `mt`, and `auto` share parsing, validation, and verse expansion. Masoretic Joel 4, Malachi 3:19–24, the two-verse Psalm superscriptions, Jonah 2:11, and Isaiah 8:23 expand with MT chapter lengths. English Joel 3:21 stays valid.
- **Publisher limits use exact ratios.** Word and verse shares are compared before rounding. Crossway ESV and Thomas Nelson NKJV breach a book only above 50% (Haggai 19/38 passes, 20/38 fails). Lockman NASB, Biblica NIV, and Tyndale NLT breach on a complete book (2 John 12/13 passes, 13/13 fails). A bare `ESV` or `copyright` is not a copyright notice. A clean Crossway file emits advisory `SV504` and still exits 0 under `--strict`.
- **Strong's and CLI.** Zero-padded tags normalize before the range and denylist checks (`G02717` is `G2717`; Hebrew bounds are `H1`–`H8674`). Malformed identifiers are `SV305`. `audit` accepts multiple files. HTTP 5xx Sefaria responses are not cached. JSON and MCP output stay UTF-8 when the process encoding is cp1252.

## What's New in v2.1.0

- **Greek Strong's denylist (105 numbers).** The linter rejects 101 unassigned Greek Strong's numbers — `G2717` and `G3203` through `G3302` inclusive — and 4 excluded concordance keys: `G1400`, `G1418`, `G4452`, and `G5104`. Each one is an **SV304** error (`invalid/unassigned Strong's number`), including when the integer sits inside `G1`–`G5624`. Valid neighbors pass, including `G2716`, `G2718`, `G3202`, and `G3303`. Denied numbers stay invalid when a lexicon extension lists them. Numbers outside `G1`–`G5624` remain **SV301**.
- **Single-book 50% quotation cap.** `crossway-esv-2025`, `biblica-niv`, `tyndale-nlt`, and `thomas-nelson-nkjv` require quotations to stay under 50% of any one Bible book. The share is unique verses cited in that book divided by its canonical verse count, so short books use their real lengths: 2 John 13, 3 John 15, Obadiah 21, Philemon 25, and Jude 25. Quoting 7 of 13 verses in 2 John, 8 of 15 in 3 John, 11 of 21 in Obadiah, or 13 of 25 in Philemon or Jude fails with **SV505**. Quoting 6 of 13 verses in 2 John passes. An exact half of a book also fails.
- **`thomas-nelson-nkjv`.** Thomas Nelson NKJV gratis-use profile: up to 500 verses, less than 25% of the total text, and less than 50% of any single book, with the required copyright notice. Source: the HarperCollins Christian permissions checklist.

## What's New in v2.0

- **Open Study Format (`osf/v1/schema.json`):** JSON Schema 2020-12 spec + SHA-256 `content_hash` validator (`scripture-verify osf validate`).
- **Dated Publisher Quotation Profiles:** `lockman-nasb`, `crossway-esv-2025`, `biblica-niv`, and `tyndale-nlt` with exact `>` vs `>=` boundary enforcement and AI/LLM license advisories (`SV504`).
- **Stable Diagnostic Codes (`SV101`–`SV701`) & Separate Status Dimensions:** Never returns an ambiguous `verified: true`; reports `reference_exists`, `quotation_match`, `lexical_occurrence`, `permissions_status`, and `source_availability` separately.
- **SARIF 2.1.0 Output (`--format sarif`):** Native GitHub Code Scanning / PR annotations via `action.yml`.
- **Offline-First CI & Hebrew/MT Versification Offsets:** Bundled dated Sefaria snapshot (`--offline`) and Masoretic vs English versification mapping (Psalms superscriptions, Joel, Malachi) so valid MT citations never false-fail.
- **Read-Only MCP Server (`scripture-verify-mcp`):** Exposes `verify_references`, `check_publisher_compliance`, `validate_osf_study`, and `lookup_sefaria_cached` with an MCP Registry `server.json`.

## Quickstart

```bash
# Until the owner publishes the package index release, install from git.
pip install "git+https://github.com/tinashesydney/scripture-verify.git"

# After that owner publishes scripture-verify on PyPI:
# pip install scripture-verify

# Full offline audit with dated publisher profile and SARIF output
scripture-verify audit study.md --offline --profile crossway-esv-2025 --strict --format sarif

# List built-in dated publisher quotation profiles
scripture-verify profiles

# Validate an Open Study Format (OSF v1) JSON study and its RFC 8785 content_hash
scripture-verify osf validate study.osf.json --verify-hash

# Rewrite a legacy content_hash
scripture-verify osf hash --write study.osf.json

# Print OSIS and USFM for citations in a file
scripture-verify refs study.md --format osis

# Lock Sefaria citations for offline CI, then fail closed on anything missing
scripture-verify sefaria lock study.md -o sefaria.lock.json
scripture-verify audit study.md --offline --lock sefaria.lock.json --strict

# Offline diagnostics
scripture-verify doctor

# Run the read-only stdio MCP server
scripture-verify mcp
```

## Use with Grok Build (MCP)

`scripture-verify mcp` is a read-only stdio MCP server (JSON-RPC 2.0, protocol `2025-06-18`). Grok Build and other MCP clients start that process and call four tools: `verify_references`, `check_publisher_compliance`, `validate_osf_study`, and `lookup_sefaria_cached`. The MCP Registry name is `io.github.tinashesydney/scripture-verify` ([server.json](server.json)).

Install the CLI as in [Quickstart](#quickstart). The package is not on PyPI yet, so install from git. After install, `scripture-verify` must be on the `PATH` of the MCP client.

```bash
scripture-verify mcp --help
```

`scripture-verify mcp` accepts two flags:

| Flag | Effect |
| --- | --- |
| `--allow-dir DIR` | Directory `validate_osf_study` may read. Repeatable. Default: the process working directory. |
| `--allow-network` | Lets `verify_references` call Sefaria when the tool argument `offline` is `false`. |

Without `--allow-network`, `verify_references` stays on the bundled Sefaria snapshot even if `offline` is `false`. `lookup_sefaria_cached` never uses the network. `validate_osf_study` takes exactly one of `study` or `path`. A `path` must be a `.json` file of at most 5,000,000 bytes inside an allowed directory.

The console script `scripture-verify-mcp` starts the same stdio loop. Pass `--allow-dir` and `--allow-network` on `scripture-verify mcp`. `scripture-verify-mcp` does not parse those flags.

### Grok Build

In the Agents Window or editor, add a project server in [`.cursor/mcp.json`](https://docs.grok.com/build/agents-window/mcp) (or `~/.cursor/mcp.json` for every local project):

```json
{
  "mcpServers": {
    "scripture-verify": {
      "type": "stdio",
      "command": "scripture-verify",
      "args": ["mcp", "--allow-dir", "${workspaceFolder}"]
    }
  }
}
```

`${workspaceFolder}` is the project root that contains `.cursor/mcp.json`. Reload MCP servers after saving.

In the Terminal UI, add the same stdio server with [`grok mcp add`](https://docs.grok.com/build/features/mcp-servers), or use the project file [`.grok/config.toml`](.grok/config.toml). Agent hosts should follow [AGENTS.md](AGENTS.md).

```bash
grok mcp add scripture-verify -- scripture-verify mcp --allow-dir .
```

```toml
[mcp_servers.scripture-verify]
command = "scripture-verify"
args = ["mcp", "--allow-dir", "."]
```

The Terminal UI also reads `.cursor/mcp.json`. Check the connection with `grok mcp doctor scripture-verify`.

After the owner publishes `scripture-verify` on PyPI, a client can start the server without a separate install. That is the command recorded in `server.json`:

```bash
uvx scripture-verify mcp
```

Until then, point `uvx` at the git repository:

```bash
uvx --from "git+https://github.com/tinashesydney/scripture-verify.git" scripture-verify mcp
```

### Other MCP clients

Any stdio MCP client can use the same command. Claude Desktop uses `mcpServers` with `"command": "scripture-verify"` and `"args": ["mcp"]`.

| Tool | What it does |
| --- | --- |
| `verify_references` | Lint Scripture citations, Strong's numbers, and rabbinic references in `text`. Optional `profile` and `offline` (default `true`). |
| `check_publisher_compliance` | Check quotation limits for `text` against a dated publisher `profile`. |
| `validate_osf_study` | Validate an OSF v1 study from inline `study` or a `path`. Optional `verify_hash`. |
| `lookup_sefaria_cached` | Resolve a rabbinic `ref` against the offline Sefaria snapshot. |

## Stable Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Pass. Advisory `SV504` alone does not fail `--strict`. `osf hash` also exits 0 when it prints a digest. |
| `1` | Verification errors found (`--strict`, or `--fail-on error` / `--fail-on warning`) |
| `2` | Warnings found (`--strict`, excluding advisory `SV504`, or any warning with `--fail-on warning`) |
| `3` | Usage error, missing path, invalid flag, unreadable input, or OSF structural error (`SV601`, `SV603`, `SV604`, `SV605`; `osf validate --verify-hash` also uses 3 for `SV602`) |
| `4` | External source unavailable (offline cache miss or network failure) under `--strict` |

`osf validate`, `osf hash`, and `osf verify` agree on exit 3 for `SV601` and `SV603`–`SV605`. `osf hash` exits 0 for a document whose only problem is a stale or legacy content hash, and `osf hash --write` replaces that hash only when the rewritten file would pass `osf validate --verify-hash`.

`--fail-on never` exits 0 when the report contains citation findings or warnings. It does not turn a structural OSF error, an unreadable file, or a failed `osf hash --write` into success. Inline `<!-- scripture-verify: disable=SV103 -->` suppresses that code from the comment through the end of the file.

Optional URI fields such as `source_url` are omitted when there is no URL. `""`, whitespace, and `null` are rejected. `SV604` treats every `id` in the file, including the study id, as one namespace. `SV603` checks that a reference points at an id in the collection that field names.

## License

MIT License — see [LICENSE](LICENSE) and [DATA-LICENSE.md](DATA-LICENSE.md).
