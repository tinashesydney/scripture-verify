"""Command-line interface for scripture-verify."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from scripture_verify.audit import MAX_BYTES, AuditOptions, audit_path, audit_paths
from scripture_verify.cache import ResultCache
from scripture_verify.config import load_project_config
from scripture_verify.canon import BOOKS, USFM_CODE
from scripture_verify.diagnostics import ADVISORY_WARNING_CODES, DIAGNOSTICS, get_rule
from scripture_verify.jcs import JcsError, jcs_self_check
from scripture_verify.models import WARNING, AuditReport, default_dimensions
from scripture_verify.osf import (
    _STRUCTURAL_EXIT_CODES,
    hash_osf_file,
    load_osf_schema,
    validate_osf_file,
    verify_osf_file,
)
from scripture_verify.profiles import PROFILES, list_profiles
from scripture_verify.report import emit_report
from scripture_verify.scripture import find_scripture_refs
from scripture_verify.sefaria import (
    SefariaClient,
    build_sefaria_lock,
    load_offline_snapshot,
    load_sefaria_lock,
)
from scripture_verify.textutil import configure_utf8_stdio, read_utf8_bounded, write_stdout
from scripture_verify.version import __version__

# Stable exit codes:
# 0 = pass, or osf hash printed a digest it can store
# 1 = verification errors (in --strict, or when --fail-on reaches them)
# 2 = warnings found (in --strict, excluding advisory SV504 unless --fail-on warning)
# 3 = usage / missing path / invalid argument / OSF structural error (SV601–SV605)
# 4 = network / source unavailable
# --fail-on never does not turn a structural OSF error or a failed rewrite into success.
# osf hash exits 3 for SV601 and SV603–SV605. A stale content_hash (SV602) is the
# condition hash exists to repair, so that command exits 0 and prints the digest.
EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_WARNINGS = 2
EXIT_USAGE = 3
EXIT_UNAVAILABLE = 4


class ScriptureArgumentParser(argparse.ArgumentParser):
    """Argument parser whose usage errors exit 3, matching the CLI contract."""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def build_parser() -> ScriptureArgumentParser:
    parser = ScriptureArgumentParser(
        prog="scripture-verify",
        description=(
            "Lint Scripture citations, publisher quotation limits, rabbinic citations, "
            "Strong's numbers, and Open Study Format (OSF v1) files."
        ),
    )
    parser.add_argument("--version", action="version", version=f"scripture-verify {__version__}")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--format",
        choices=("text", "json", "markdown", "sarif"),
        default="text",
        help="output format (default: text)",
    )
    shared.add_argument(
        "--strict",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "exit 1 on errors, 2 on warnings other than advisory SV504, "
            "or 4 when external sources are unavailable"
        ),
    )
    shared.add_argument(
        "--fail-on",
        choices=("error", "warning", "never"),
        default=None,
        help=(
            "exit threshold. error: errors only. warning: errors and every warning, including SV504. "
            "never: exit 0. With --strict and no --fail-on, non-advisory warnings fail the run."
        ),
    )
    shared.add_argument(
        "--verbose",
        action="store_true",
        help="include informational notes in text, markdown, and SARIF output",
    )
    shared.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write the report to FILE instead of stdout",
    )
    shared.add_argument(
        "--versification",
        choices=("english", "mt", "auto"),
        default="auto",
        help="verse numbering used while parsing scripture citations (default: auto)",
    )
    limits = argparse.ArgumentParser(add_help=False)
    limits.add_argument(
        "--profile",
        choices=sorted(PROFILES),
        default=None,
        help=(
            "dated publisher quotation profile "
            "(lockman-nasb, crossway-esv-2025, biblica-niv, tyndale-nlt, thomas-nelson-nkjv)"
        ),
    )
    limits.add_argument("--max-verses", type=int, default=None, help="override verse-occurrence ceiling")
    limits.add_argument(
        "--max-percent",
        type=float,
        default=None,
        help="override maximum percent of words that may be quoted scripture",
    )
    limits.add_argument(
        "--require-copyright",
        action="store_true",
        default=None,
        help="report an error when no copyright or permission notice is present",
    )
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument(
        "--offline",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="use cache and bundled snapshot only; do not call Sefaria",
    )
    network.add_argument(
        "--cache",
        type=Path,
        default=None,
        help="cache file (default: $XDG_CACHE_HOME/scripture-verify/cache.json or ~/.cache/scripture-verify/cache.json)",
    )
    network.add_argument("--no-cache", action="store_true", help="do not read or write the lookup cache")
    network.add_argument("--timeout", type=float, default=12.0, help="Sefaria request timeout in seconds")
    network.add_argument(
        "--min-interval",
        type=float,
        default=0.4,
        help="minimum seconds between Sefaria requests (default: 0.4)",
    )

    sub = parser.add_subparsers(dest="command", required=True, parser_class=ScriptureArgumentParser)
    audit = sub.add_parser("audit", parents=[shared, limits, network], help="run every enabled verifier on files or directories")
    audit.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="Markdown, text, or JSON files, or directories of them",
    )
    audit.add_argument("--no-scripture", action="store_true", help="skip quotation compliance")
    audit.add_argument("--no-sefaria", action="store_true", help="skip rabbinic citation checks")
    audit.add_argument("--no-strongs", action="store_true", help="skip Strong's number checks")
    audit.add_argument("--lexicon", type=Path, default=None, help="JSON or CSV lexicon extension")
    audit.add_argument(
        "--lock",
        type=Path,
        default=None,
        help="Sefaria lockfile. With --offline, a citation missing from the file is SV404.",
    )

    sefaria = sub.add_parser("sefaria", help="look up one citation on Sefaria, or write a lockfile")
    sefaria_sub = sefaria.add_subparsers(
        dest="sefaria_command",
        required=True,
        parser_class=ScriptureArgumentParser,
    )
    lookup = sefaria_sub.add_parser("lookup", parents=[shared, network], help="look up one citation on Sefaria")
    lookup.add_argument("ref", help="citation to resolve, for example 'Chullin 91a'")
    lock = sefaria_sub.add_parser("lock", help="write a Sefaria lockfile for citations found in PATHS")
    lock.add_argument("paths", nargs="+", type=Path, help="files or directories to scan")
    lock.add_argument("-o", "--output", type=Path, required=True, help="lockfile to write")
    lock.add_argument("--offline", action="store_true", help="lock citations the bundled snapshot can verify")
    lock.add_argument("--timeout", type=float, default=12.0)
    lock.add_argument("--min-interval", type=float, default=0.4)

    compliance = sub.add_parser(
        "compliance",
        parents=[shared, limits],
        help="check scripture quotation limits for a file or directory",
    )
    compliance.add_argument("path", type=Path, help="Markdown, text, or JSON file, or a directory of them")

    osf_parser = sub.add_parser("osf", help="Open Study Format (OSF v1) utilities")
    osf_sub = osf_parser.add_subparsers(
        dest="osf_command",
        required=True,
        parser_class=ScriptureArgumentParser,
    )
    osf_val = osf_sub.add_parser("validate", parents=[shared], help="validate OSF v1 study JSON files")
    osf_val.add_argument("paths", nargs="+", type=Path, help="OSF v1 JSON files")
    osf_val.add_argument("--verify-hash", action="store_true", help="verify content_hash matches RFC 8785 canonical JSON")
    osf_verify = osf_sub.add_parser(
        "verify",
        parents=[shared, network],
        help="derive verification dimensions for passages, Strong's steps, and rabbinic notes",
    )
    osf_verify.add_argument("paths", nargs="+", type=Path, help="OSF v1 JSON files")
    osf_verify.add_argument(
        "--lock",
        type=Path,
        default=None,
        help="Sefaria lockfile. With --offline, a citation missing from the file is SV404.",
    )
    osf_hash = osf_sub.add_parser("hash", help="print or write the RFC 8785 content_hash")
    osf_hash.add_argument("path", type=Path, help="OSF v1 JSON file")
    osf_hash.add_argument(
        "--write",
        action="store_true",
        help="store the hash in the file's content_hash field (never enabled by project config)",
    )

    refs = sub.add_parser("refs", help="print scripture references as OSIS, USFM, or JSON")
    refs.add_argument("path", type=Path, help="file to scan")
    refs.add_argument("--format", choices=("osis", "usfm", "json"), default="json")
    refs.add_argument("--versification", choices=("english", "mt", "auto"), default="auto")
    refs.add_argument("--output", type=Path, default=None, help="write the references to FILE")

    doctor = sub.add_parser("doctor", help="report whether offline checks can run")
    doctor.add_argument("--format", choices=("text", "json"), default="text")

    mcp = sub.add_parser("mcp", help="run the read-only stdio MCP server")
    mcp.add_argument(
        "--allow-dir",
        action="append",
        type=Path,
        default=None,
        help="directory validate_osf_study may read (repeatable; default: the working directory)",
    )
    mcp.add_argument(
        "--allow-network",
        action="store_true",
        help="allow verify_references to call Sefaria when its offline argument is false",
    )

    profiles_cmd = sub.add_parser("profiles", help="list dated publisher quotation profiles")
    profiles_cmd.add_argument("--format", choices=("text", "json"), default="text")

    explain = sub.add_parser("explain", help="print one diagnostic code, including its fix hint")
    explain.add_argument("code", help="diagnostic code, for example SV101")
    explain.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def _explicit_options(argv: list[str]) -> set[str]:
    """Destinations the user set on the command line, before ``--``."""

    found: set[str] = set()
    for token in argv:
        if token == "--":
            break
        if token in {"--strict", "--no-strict"} or token.startswith(("--strict=", "--no-strict=")):
            found.add("strict")
        elif token == "--fail-on" or token.startswith("--fail-on="):
            found.add("fail_on")
        elif token == "--output" or token.startswith("--output=") or token == "-o":
            found.add("output")
        elif token == "--write":
            found.add("write")
    return found


def _config_for_argv(config: dict[str, object], argv: list[str]) -> dict[str, object]:
    """Drop project defaults that would weaken an explicit command-line choice."""

    chosen = dict(config)
    explicit = _explicit_options(argv)
    if "strict" in explicit and "fail_on" not in explicit:
        chosen.pop("fail_on", None)
    if "output" in explicit:
        chosen.pop("output", None)
    chosen.pop("write", None)
    return chosen


def _apply_config_defaults(parser: argparse.ArgumentParser, config: dict[str, object]) -> None:
    """Set parser defaults from project config. Explicit CLI flags still win.

    A default is applied only when it is one of that argument's choices, so
    ``format = "sarif"`` does not become the default of ``refs --format``.
    """

    def visit(node: argparse.ArgumentParser) -> None:
        chosen: dict[str, object] = {}
        for action in node._actions:
            if action.dest not in config:
                continue
            value = config[action.dest]
            if action.choices is not None and value not in action.choices:
                continue
            chosen[action.dest] = value
        if chosen:
            node.set_defaults(**chosen)
        for action in node._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    visit(child)

    visit(parser)


def _normalize_argv(argv: list[str]) -> list[str]:
    """Keep ``sefaria CITATION`` working beside ``sefaria lock``."""

    if not argv or argv[0] != "sefaria":
        return argv
    rest = argv[1:]
    if not rest or rest[0] in {"lock", "lookup", "-h", "--help"}:
        return argv
    return ["sefaria", "lookup", *rest]


def default_cache_path() -> Path:
    """User cache file, never a file in the working directory."""

    base = os.environ.get("XDG_CACHE_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".cache"
    return root / "scripture-verify" / "cache.json"


def _cache_for(args: argparse.Namespace) -> ResultCache | None:
    if getattr(args, "no_cache", False):
        return ResultCache(None, enabled=False)
    explicit = getattr(args, "cache", None) is not None
    # A repo-local or user cache must not override the offline snapshot unless requested.
    if getattr(args, "offline", False) and not explicit:
        return ResultCache(None, enabled=False)
    path = args.cache if explicit else default_cache_path()
    return ResultCache(path, enabled=True)


def _exit_for(report: AuditReport, *, strict: bool, fail_on: str | None) -> int:
    mode = fail_on if fail_on is not None else ("warning" if strict else "never")
    if mode == "never":
        return EXIT_OK
    if report.error_count:
        return EXIT_ERRORS
    if strict and report.dimensions.get("source_availability") == "unavailable":
        return EXIT_UNAVAILABLE
    if mode == "warning":
        warnings = [
            finding
            for finding in report.findings
            if finding.severity == WARNING
            and (fail_on == "warning" or finding.code not in ADVISORY_WARNING_CODES)
        ]
        if warnings:
            return EXIT_WARNINGS
    return EXIT_OK


def _require_path(path: Path) -> int | None:
    if path.exists():
        return None
    print(f"path not found: {path}", file=sys.stderr)
    return EXIT_USAGE


def _validate_limits(args: argparse.Namespace) -> int | None:
    if args.max_verses is not None and args.max_verses < 0:
        print("max-verses must be >= 0", file=sys.stderr)
        return EXIT_USAGE
    if args.max_percent is not None and not 0 <= args.max_percent <= 100:
        print("max-percent must be between 0 and 100", file=sys.stderr)
        return EXIT_USAGE
    return None


def _emit(report: AuditReport, args: argparse.Namespace) -> None:
    emit_report(
        report,
        args.format,
        verbose=args.verbose,
        output=getattr(args, "output", None),
    )


def _cmd_audit(args: argparse.Namespace) -> int:
    for path in args.paths:
        missing = _require_path(path)
        if missing is not None:
            return missing
    bad_limits = _validate_limits(args)
    if bad_limits is not None:
        return bad_limits
    options = AuditOptions(
        scripture=not args.no_scripture,
        sefaria=not args.no_sefaria,
        strongs=not args.no_strongs,
        offline=args.offline,
        strict=args.strict,
        max_verses=args.max_verses,
        max_percent=args.max_percent,
        require_copyright=args.require_copyright,
        profile=args.profile,
        lexicon=args.lexicon,
        cache=_cache_for(args),
        timeout=args.timeout,
        min_interval=args.min_interval,
        versification=args.versification,
        lock=args.lock,
    )
    try:
        report = audit_paths(list(args.paths), options)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    _emit(report, args)
    return _exit_for(report, strict=args.strict, fail_on=args.fail_on)


def _cmd_compliance(args: argparse.Namespace) -> int:
    missing = _require_path(args.path)
    if missing is not None:
        return missing
    bad_limits = _validate_limits(args)
    if bad_limits is not None:
        return bad_limits
    options = AuditOptions(
        scripture=True,
        sefaria=False,
        strongs=False,
        max_verses=args.max_verses,
        max_percent=args.max_percent,
        require_copyright=args.require_copyright,
        profile=args.profile,
        versification=args.versification,
    )
    try:
        report = audit_path(args.path, options)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    _emit(report, args)
    return _exit_for(report, strict=args.strict, fail_on=args.fail_on)


def _cmd_sefaria(args: argparse.Namespace) -> int:
    if args.sefaria_command == "lock":
        return _cmd_sefaria_lock(args)
    client = SefariaClient(
        cache=_cache_for(args),
        offline=args.offline,
        timeout=args.timeout,
        min_interval=args.min_interval,
    )
    result = client.lookup(args.ref)
    if client.cache is not None:
        client.cache.save()
    if args.format == "json":
        rendered = json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n"
    elif args.format == "markdown":
        rendered = "\n".join(
            [
                f"# {result.canonical or result.query}",
                "",
                f"- Status: {result.status}",
                f"- Query: {result.query}",
                f"- Canonical: {result.canonical or ''}",
                f"- URL: {result.url or ''}",
                "",
                result.snippet or result.message,
                "",
            ]
        )
    else:
        lines = [result.canonical or result.query, f"Status: {result.status}"]
        if result.url:
            lines.append(f"URL: {result.url}")
        if result.snippet:
            lines.append(f"Snippet: {result.snippet}")
        elif result.message:
            lines.append(result.message)
        rendered = "\n".join(lines) + "\n"
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    elif args.format == "text":
        sys.stdout.write(rendered)
    else:
        write_stdout(rendered)
    if result.status == "verified":
        return EXIT_OK
    if result.status == "unavailable":
        return EXIT_UNAVAILABLE
    return EXIT_ERRORS


def _cmd_sefaria_lock(args: argparse.Namespace) -> int:
    for path in args.paths:
        missing = _require_path(path)
        if missing is not None:
            return missing
    client = SefariaClient(
        offline=args.offline,
        timeout=args.timeout,
        min_interval=args.min_interval,
    )
    try:
        payload = build_sefaria_lock(list(args.paths), client)
    except (OSError, UnicodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(payload['entries'])} entries to {args.output}", file=sys.stderr)
    return EXIT_OK


_CHECK_RANK = {"fail": 0, "warn": 1, "not_checked": 2, "pass": 3}
_SOURCE_RANK = {"unavailable": 0, "not_checked": 1, "offline_snapshot": 2, "available": 3}
_CHECK_DIMENSIONS = (
    "reference_exists",
    "quotation_match",
    "lexical_occurrence",
    "permissions_status",
)


def _strictest(values, rank: dict[str, int]) -> str:
    def sort_key(value: str) -> tuple[int, str]:
        return (rank.get(value, len(rank)), value)

    return min(values, key=sort_key)


def reduce_dimensions(reports: list[AuditReport]) -> dict[str, str]:
    """Reduce each dimension on its own, independent of report order.

    Check dimensions use ``fail > warn > not_checked > pass``. Source
    availability uses ``unavailable > not_checked > offline_snapshot > available``.
    """

    if not reports:
        return default_dimensions()
    reduced = {
        key: _strictest(
            (report.dimensions.get(key, "not_checked") for report in reports),
            _CHECK_RANK,
        )
        for key in _CHECK_DIMENSIONS
    }
    reduced["source_availability"] = _strictest(
        (report.dimensions.get("source_availability", "not_checked") for report in reports),
        _SOURCE_RANK,
    )
    return reduced


def _combine(reports: list[AuditReport]) -> AuditReport:
    files: list[str] = []
    findings = []
    file_dimensions: list[dict] = []
    for report in reports:
        files.extend(report.files)
        findings.extend(report.findings)
        paths = report.files or [""]
        attested = dict(report.attested_dimensions) if report.attested_dimensions else None
        for path in paths:
            entry = {"path": path, "dimensions": dict(report.dimensions)}
            if attested is not None:
                entry["attested_dimensions"] = attested
            file_dimensions.append(entry)
    attested_sources = [
        AuditReport(files=report.files or [""], dimensions=dict(report.attested_dimensions))
        for report in reports
        if report.attested_dimensions
    ]
    pointers: dict[str, list[str]] = {}
    for report in reports:
        for key, values in report.dimension_pointers.items():
            bucket = pointers.setdefault(key, [])
            for value in values:
                if value not in bucket:
                    bucket.append(value)
    dimensions = reduce_dimensions(reports)
    return AuditReport(
        files=files,
        findings=findings,
        dimensions=dimensions,
        observed_dimensions=dict(dimensions),
        effective_dimensions=dict(dimensions),
        file_dimensions=file_dimensions,
        attested_dimensions=reduce_dimensions(attested_sources) if attested_sources else None,
        dimension_pointers=pointers,
    )


def _cmd_osf(args: argparse.Namespace) -> int:
    if args.osf_command == "hash":
        return _cmd_osf_hash(args)
    if args.osf_command == "verify":
        return _cmd_osf_verify(args)
    if args.osf_command != "validate":
        return EXIT_USAGE
    reports: list[AuditReport] = []
    for path in args.paths:
        missing = _require_path(path)
        if missing is not None:
            return missing
        reports.append(validate_osf_file(path, verify_hash=args.verify_hash))
    report = _combine(reports)
    _emit(report, args)
    if report.error_count:
        return EXIT_USAGE
    return _exit_for(report, strict=args.strict, fail_on=args.fail_on)


def _cmd_osf_verify(args: argparse.Namespace) -> int:
    reports: list[AuditReport] = []
    lock_entries = None
    if args.lock is not None:
        if not args.lock.is_file():
            print(f"lockfile not found: {args.lock}", file=sys.stderr)
            return EXIT_USAGE
        try:
            lock_entries = load_sefaria_lock(args.lock)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_USAGE
    for path in args.paths:
        missing = _require_path(path)
        if missing is not None:
            return missing
        reports.append(verify_osf_file(path, offline=args.offline, lock=lock_entries))
    report = _combine(reports)
    _emit(report, args)
    if _structural_osf_errors(report):
        return EXIT_USAGE
    return _exit_for(report, strict=args.strict, fail_on=args.fail_on)


def _structural_osf_errors(report: AuditReport) -> bool:
    return any(
        finding.severity == "error" and finding.code in _STRUCTURAL_EXIT_CODES for finding in report.findings
    )


def _cmd_osf_hash(args: argparse.Namespace) -> int:
    missing = _require_path(args.path)
    if missing is not None:
        return missing
    digest, report = hash_osf_file(args.path, write=bool(args.write))
    if digest is None:
        for finding in report.findings:
            if finding.severity != "error":
                continue
            message = finding.message
            if finding.code and not message.startswith(finding.code):
                message = f"{finding.code}: {message}"
            print(message, file=sys.stderr)
        return EXIT_USAGE
    write_stdout(digest + "\n")
    return EXIT_OK


def _cmd_refs(args: argparse.Namespace) -> int:
    missing = _require_path(args.path)
    if missing is not None:
        return missing
    try:
        text = read_utf8_bounded(args.path, MAX_BYTES)
    except UnicodeError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    refs = find_scripture_refs(text, versification=args.versification)
    if args.format == "json":
        payload = [
            {
                "raw": ref.raw,
                "book": ref.book,
                "line": ref.line,
                "column": ref.column,
                "valid": ref.valid,
                "osis": ref.to_osis(),
                "usfm": ref.to_usfm(),
                "versification": ref.versification,
            }
            for ref in refs
        ]
        rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    elif args.format == "osis":
        rendered = "".join(ref.to_osis() + "\n" for ref in refs)
    else:
        rendered = "".join(ref.to_usfm() + "\n" for ref in refs)
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        write_stdout(rendered)
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    add("python", True, sys.version.split()[0])
    add("version", bool(__version__), __version__)
    try:
        import importlib.metadata as importlib_metadata

        import jsonschema  # type: ignore[import-untyped]  # noqa: F401

        add("jsonschema", True, importlib_metadata.version("jsonschema"))
    except ImportError:
        add("jsonschema", False, "not installed; OSF validation fails closed")
    except importlib_metadata.PackageNotFoundError:
        add("jsonschema", True, "installed")
    try:
        schema = load_osf_schema()
        add("osf-schema", schema.get("$schema", "").endswith("2020-12/schema"), str(schema.get("$id", "")))
    except (OSError, json.JSONDecodeError, UnicodeError) as exc:
        add("osf-schema", False, str(exc))
    snapshot = load_offline_snapshot()
    add("sefaria-snapshot", bool(snapshot), f"{len(snapshot)} entries")
    add("profiles", len(PROFILES) >= 5, ", ".join(sorted(PROFILES)))
    protocanon = [book for book in BOOKS if book.testament in {"ot", "nt"}]
    missing_usfm = [book.name for book in protocanon if not book.usfm]
    add(
        "usfm",
        len(USFM_CODE) == 66 and not missing_usfm,
        f"{len(USFM_CODE)} protocanonical codes",
    )
    try:
        jcs_self_check()
        add("rfc8785", True, "32.0, -0.0, 1e-7, and 1e16 match")
    except JcsError as exc:
        add("rfc8785", False, str(exc))
    needed = {"SV504", "SV404", "SV603", "SV604", "SV605", "SV606", "SV607", "SV608", "SV702"}
    add("diagnostics", needed <= set(DIAGNOSTICS), " ".join(sorted(needed)))
    ok = all(item["ok"] for item in checks)
    if args.format == "json":
        write_stdout(json.dumps({"ok": ok, "checks": checks}, indent=2, ensure_ascii=False) + "\n")
    else:
        for item in checks:
            mark = "ok" if item["ok"] else "fail"
            print(f"{mark:4} {item['name']}: {item['detail']}")
    return EXIT_OK if ok else EXIT_ERRORS


def _cmd_mcp(args: argparse.Namespace) -> int:
    from scripture_verify.mcp_server import main as mcp_main
    from scripture_verify.mcp_server import set_allow_dirs

    from scripture_verify.mcp_server import set_allow_network

    set_allow_dirs(list(args.allow_dir) if args.allow_dir else [Path.cwd()])
    set_allow_network(bool(args.allow_network))
    return mcp_main()


def _cmd_explain(args: argparse.Namespace) -> int:
    code = str(args.code).strip().upper()
    rule = get_rule(code)
    if rule is None:
        print(f"Unknown diagnostic code: {args.code}", file=sys.stderr)
        return EXIT_WARNINGS
    payload = {
        "code": rule.code,
        "name": rule.name,
        "level": rule.default_level,
        "category": rule.category,
        "short_description": rule.short_description,
        "full_description": rule.full_description,
        "help": rule.help_text,
        "fix_hint": rule.fix_hint,
    }
    if args.format == "json":
        write_stdout(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return EXIT_OK
    print(f"{rule.code} {rule.name}")
    print(f"Level: {rule.default_level}")
    print(f"Category: {rule.category}")
    print(rule.short_description)
    if rule.full_description:
        print(rule.full_description)
    if rule.help_text:
        print(rule.help_text)
    print(f"Fix: {rule.fix_hint}")
    return EXIT_OK


def _cmd_profiles(args: argparse.Namespace) -> int:
    profiles = list_profiles()
    if args.format == "json":
        write_stdout(json.dumps([p.to_dict() for p in profiles], indent=2, ensure_ascii=False) + "\n")
        return EXIT_OK
    for p in profiles:
        op = "<" if p.percent_operator == "gte" else "<="
        ai = "AI license required" if p.ai_requires_license else "check AI policy"
        if p.max_book_percent is None:
            book = "no book cap"
        elif p.book_percent_operator == "gt":
            book = f"<={p.max_book_percent:g}%/book"
        else:
            book = f"<{p.max_book_percent:g}%/book"
        print(
            f"{p.id:22s} | {p.publisher:28s} | <= {p.max_verses} verses | "
            f"{op} {p.max_percent:g}% | {book:12s} | {p.effective_date} | {ai}"
        )
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        config = load_project_config()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    _apply_config_defaults(parser, _config_for_argv(config, raw))
    args = parser.parse_args(_normalize_argv(raw))
    if args.command == "audit":
        return _cmd_audit(args)
    if args.command == "compliance":
        return _cmd_compliance(args)
    if args.command == "sefaria":
        return _cmd_sefaria(args)
    if args.command == "osf":
        return _cmd_osf(args)
    if args.command == "refs":
        return _cmd_refs(args)
    if args.command == "doctor":
        return _cmd_doctor(args)
    if args.command == "mcp":
        return _cmd_mcp(args)
    if args.command == "profiles":
        return _cmd_profiles(args)
    if args.command == "explain":
        return _cmd_explain(args)
    parser.error(f"unknown command {args.command}")
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
