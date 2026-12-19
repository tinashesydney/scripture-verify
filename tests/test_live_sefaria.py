"""Optional checks against the live Sefaria API.

Run with ``SEFARIA_LIVE=1 pytest -m live --override-ini='addopts='``.
"""

import os

import pytest

from scripture_verify.cache import ResultCache
from scripture_verify.sefaria import SefariaClient

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def _live_gate():
    if os.environ.get("SEFARIA_LIVE") != "1":
        pytest.skip("set SEFARIA_LIVE=1 to call the live Sefaria API")


def test_live_chullin_and_unknown_tractate():
    client = SefariaClient(cache=ResultCache(None, enabled=False), min_interval=0.5)
    found = client.lookup("Chullin 91a")
    assert found.status == "verified"
    assert found.canonical == "Chullin 91a"
    assert found.url == "https://www.sefaria.org/Chullin.91a"
    assert found.snippet
    missing = client.lookup("NotATractate 5a")
    assert missing.status == "not_found"
