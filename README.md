# scripture-verify

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![OSF v1](https://img.shields.io/badge/schema-OSF%20v1-1b5e4a.svg)](osf/v1/schema.json)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20read--only-5b2c6f.svg)](server.json)

**Deterministic linter for Scripture citations, dated publisher quotation profiles, rabbinic references, Strong's numbers, and Open Study Format (OSF v1) studies.** Think *Ruff or Vale for biblical citations*.

## Ecosystem (3-Repo Suite)

| Repository | Role |
| --- | --- |
| **[scripture-verify](https://github.com/tinashesydney/scripture-verify)** (this repo) | Core verification engine, **OSF v1 JSON Schema** home, SARIF 2.1.0 linter, GitHub Action, and read-only MCP server |
| **[open-bible-magazine-builder](https://github.com/tinashesydney/open-bible-magazine-builder)** | Compiles Markdown study books to magazine-style A4 PDFs, checks compliance via `scripture-verify`, and exports OSF v1 JSON |
| **[covenant-explorer](https://github.com/tinashesydney/covenant-explorer)** | Interactive web workspace that loads any OSF v1 JSON study (built-in, `?study=<https-url>`, or drag-and-drop) |

## What's New in v2.2.0

- **Numbered-book continuations.** A citation such as `John 3:16; 1 John 4:1` keeps the second book. `John 3:16,18` and `John 3:16; 4:2` still continue inside John. `Song`, `Jon`, and `1 Thes` are recognized. `4 Ezra` is 2 Esdras, not Ezra.
- **One versification resolver.** `english`, `mt`, and `auto` share parsing, validation, and verse expansion. Masoretic Joel 4, Malachi 3:19–24, the two-verse Psalm superscriptions, Jonah 2:11, and Isaiah 8:23 expand with MT chapter lengths. English Joel 3:21 stays valid.
- **Publisher limits use exact ratios.** Word and verse shares are compared before rounding. Crossway ESV and Thomas Nelson NKJV breach a book only above 50% (Haggai 19/38 passes, 20/38 fails). Lockman NASB, Biblica NIV, and Tyndale NLT breach on a complete book (2 John 12/13 passes, 13/13 fails). A bare `ESV` or `copyright` is not a copyright notice, and a clean Crossway file does not emit `SV504`.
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
pip install scripture-verify

# Full offline audit with dated publisher profile and SARIF output
scripture-verify audit study.md --offline --profile crossway-esv-2025 --strict --format sarif

# List built-in dated publisher quotation profiles
scripture-verify profiles

# Validate an Open Study Format (OSF v1) JSON study and its SHA-256 content_hash
scripture-verify osf validate study.osf.json --verify-hash

# Run the read-only stdio MCP server
scripture-verify-mcp
```

## Stable Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Pass |
| `1` | Verification errors found (in `--strict`) |
| `2` | Warnings found in `--strict` (no errors) |
| `3` | Usage error, missing path, invalid flag, or OSF schema error |
| `4` | External source unavailable (offline cache miss or network failure) |

## License

MIT License — see [LICENSE](LICENSE) and [DATA-LICENSE.md](DATA-LICENSE.md).
