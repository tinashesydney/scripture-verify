"""Hypothesis checks that OSF dimension reduction ignores order."""

from __future__ import annotations

from itertools import permutations

from hypothesis import given, settings
from hypothesis import strategies as st

from scripture_verify.cli import reduce_dimensions
from scripture_verify.models import AuditReport, default_dimensions

_CHECKS = ("reference_exists", "quotation_match", "lexical_occurrence", "permissions_status")
_CHECK_VALUES = ("fail", "warn", "not_checked", "pass")
_SOURCE_VALUES = ("unavailable", "not_checked", "offline_snapshot", "available")


@given(
    rows=st.lists(
        st.fixed_dictionaries(
            {
                **{key: st.sampled_from(_CHECK_VALUES) for key in _CHECKS},
                "source_availability": st.sampled_from(_SOURCE_VALUES),
            }
        ),
        max_size=4,
    )
)
@settings(max_examples=40, deadline=None)
def test_aggregate_dimensions_match_across_permutations(rows):
    reports = [AuditReport(files=[str(index)], dimensions=dict(row)) for index, row in enumerate(rows)]
    expected = reduce_dimensions(reports)
    if not reports:
        assert expected == default_dimensions()
    for perm in permutations(reports):
        assert reduce_dimensions(list(perm)) == expected
