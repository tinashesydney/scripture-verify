"""Verify scripture quotations, rabbinic citations, Strong's numbers, and OSF v1 studies.

The package version lives in ``scripture_verify.version``.
"""

from __future__ import annotations

import importlib
from typing import Any

from scripture_verify.version import __version__

__all__ = [
    "AuditOptions",
    "DIAGNOSTICS",
    "DiagnosticRule",
    "PROFILES",
    "PublisherProfile",
    "SefariaClient",
    "__version__",
    "audit_path",
    "check_compliance",
    "check_strongs",
    "compute_content_hash",
    "derive_dimensions",
    "detect_rabbinic",
    "get_profile",
    "get_rule",
    "list_profiles",
    "load_lexicon",
    "load_osf_schema",
    "render_sarif",
    "validate_osf_data",
    "validate_osf_file",
]

_LAZY: dict[str, tuple[str, str]] = {
    "AuditOptions": ("scripture_verify.audit", "AuditOptions"),
    "DIAGNOSTICS": ("scripture_verify.diagnostics", "DIAGNOSTICS"),
    "DiagnosticRule": ("scripture_verify.diagnostics", "DiagnosticRule"),
    "PROFILES": ("scripture_verify.profiles", "PROFILES"),
    "PublisherProfile": ("scripture_verify.profiles", "PublisherProfile"),
    "SefariaClient": ("scripture_verify.sefaria", "SefariaClient"),
    "audit_path": ("scripture_verify.audit", "audit_path"),
    "check_compliance": ("scripture_verify.compliance", "check_compliance"),
    "check_strongs": ("scripture_verify.strongs", "check_strongs"),
    "compute_content_hash": ("scripture_verify.osf", "compute_content_hash"),
    "derive_dimensions": ("scripture_verify.audit", "derive_dimensions"),
    "detect_rabbinic": ("scripture_verify.sefaria", "detect_rabbinic"),
    "get_profile": ("scripture_verify.profiles", "get_profile"),
    "get_rule": ("scripture_verify.diagnostics", "get_rule"),
    "list_profiles": ("scripture_verify.profiles", "list_profiles"),
    "load_lexicon": ("scripture_verify.strongs", "load_lexicon"),
    "load_osf_schema": ("scripture_verify.osf", "load_osf_schema"),
    "render_sarif": ("scripture_verify.report", "render_sarif"),
    "validate_osf_data": ("scripture_verify.osf", "validate_osf_data"),
    "validate_osf_file": ("scripture_verify.osf", "validate_osf_file"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(target[0])
    value = getattr(module, target[1])
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
