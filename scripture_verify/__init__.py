"""Verify scripture quotations, rabbinic citations, Strong's numbers, and OSF v1 studies.

Version 2.3.0.
"""

from scripture_verify.audit import AuditOptions, audit_path
from scripture_verify.compliance import check_compliance
from scripture_verify.diagnostics import DIAGNOSTICS, DiagnosticRule, get_rule
from scripture_verify.osf import compute_content_hash, load_osf_schema, validate_osf_data, validate_osf_file
from scripture_verify.profiles import PROFILES, PublisherProfile, get_profile, list_profiles
from scripture_verify.report import render_sarif
from scripture_verify.sefaria import SefariaClient, detect_rabbinic
from scripture_verify.strongs import check_strongs, load_lexicon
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
