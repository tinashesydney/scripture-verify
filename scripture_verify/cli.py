"""Command-line interface for scripture-verify."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripture_verify.audit import AuditOptions, audit_path, audit_paths
from scripture_verify.cache import ResultCache
from scripture_verify.models import AuditReport
from scripture_verify.osf import validate_osf_file
from scripture_verify.profiles import PROFILES, list_profiles
from scripture_verify.report import emit_report
from scripture_verify.sefaria import SefariaClient
from scripture_verify.textutil import configure_utf8_stdio, write_stdout
from scripture_verify.version import __version__

# Stable exit codes:
# 0 = pass
# 1 = errors found (in --strict, or OSF validation errors)
# 2 = warnings found in --strict (when no errors)
# 3 = usage / missing path / invalid argument / schema error
# 4 = network / source unavailable
EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_WARNINGS = 2
EXIT_USAGE = 3
EXIT_UNAVAILABLE = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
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
        action="store_true",
        help="exit 1 on errors, 2 on warnings, or 4 when external sources are unavailable",
    )
    shared.add_argument(
        "--verbose",
        action="store_true",
        help="include informational notes in text and markdown output",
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
    network.add_argument("--offline", action="store_true", help="use cache and bundled snapshot only; do not call Sefaria")
    network.add_argument("--cache", type=Path, default=None, help="cache file (default: .scripture-verify-cache.json)")
    network.add_argument("--no-cache", action="store_true", help="do not read or write the lookup cache")
    network.add_argument("--timeout", type=float, default=12.0, help="Sefaria request timeout in seconds")
    network.add_argument(
        "--min-interval",
        type=float,
        default=0.4,
        help="minimum seconds between Sefaria requests (default: 0.4)",
    )

    sub = parser.add_subparsers(dest="command", required=True)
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

    sefaria = sub.add_parser("sefaria", parents=[shared, network], help="look up one citation on Sefaria")
    sefaria.add_argument("ref", help="citation to resolve, for example 'Chullin 91a'")

    compliance = sub.add_parser(
        "compliance",
        parents=[shared, limits],
        help="check scripture quotation limits for a file or directory",
    )
    compliance.add_argument("path", type=Path, help="Markdown, text, or JSON file, or a directory of them")

    osf_parser = sub.add_parser("osf", help="Open Study Format (OSF v1) utilities")
    osf_sub = osf_parser.add_subparsers(dest="osf_command", required=True)
    osf_val = osf_sub.add_parser("validate", parents=[shared], help="validate an OSF v1 study JSON file")
    osf_val.add_argument("path", type=Path, help="path to an OSF v1 JSON file")
    osf_val.add_argument("--verify-hash", action="store_true", help="verify content_hash matches canonical study JSON")

    profiles_cmd = sub.add_parser("profiles", help="list dated publisher quotation profiles")
    profiles_cmd.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def _cache_for(args: argparse.Namespace) -> ResultCache | None:
    if getattr(args, "no_cache", False):
        return ResultCache(None, enabled=False)
    path = args.cache or (Path.cwd() / ".scripture-verify-cache.json")
    return ResultCache(path, enabled=True)


def _exit_for(report: AuditReport, strict: bool) -> int:
    if not strict:
        return EXIT_OK
    if report.error_count:
        return EXIT_ERRORS
    if report.dimensions.get("source_availability") == "unavailable":
        return EXIT_UNAVAILABLE
    if report.warning_count:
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
    )
    try:
        report = audit_paths(list(args.paths), options)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    emit_report(report, args.format, verbose=args.verbose)
    return _exit_for(report, args.strict)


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
    )
    try:
        report = audit_path(args.path, options)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    emit_report(report, args.format, verbose=args.verbose)
    return _exit_for(report, args.strict)


def _cmd_sefaria(args: argparse.Namespace) -> int:
    client = SefariaClient(
        cache=_cache_for(args),
        offline=args.offline,
        timeout=args.timeout,
        min_interval=args.min_interval,
    )
    result = client.lookup(args.ref)
    if client.cache is not None:
        client.cache.save()
    payload = result.to_dict()
    if args.format == "json":
        write_stdout(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    elif args.format == "markdown":
        lines = [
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
        sys.stdout.write("\n".join(lines))
    else:
        print(result.canonical or result.query)
        print(f"Status: {result.status}")
        if result.url:
            print(f"URL: {result.url}")
        if result.snippet:
            print(f"Snippet: {result.snippet}")
        elif result.message:
            print(result.message)
    if result.status == "verified":
        return EXIT_OK
    if result.status == "unavailable":
        return EXIT_UNAVAILABLE
    return EXIT_ERRORS


def _cmd_osf(args: argparse.Namespace) -> int:
    if args.osf_command == "validate":
        missing = _require_path(args.path)
        if missing is not None:
            return missing
        report = validate_osf_file(args.path, verify_hash=args.verify_hash)
        emit_report(report, args.format, verbose=args.verbose)
        if report.error_count:
            return EXIT_USAGE
        return EXIT_OK
    return EXIT_USAGE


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
    args = parser.parse_args(argv)
    if args.command == "audit":
        return _cmd_audit(args)
    if args.command == "compliance":
        return _cmd_compliance(args)
    if args.command == "sefaria":
        return _cmd_sefaria(args)
    if args.command == "osf":
        return _cmd_osf(args)
    if args.command == "profiles":
        return _cmd_profiles(args)
    parser.error(f"unknown command {args.command}")
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
