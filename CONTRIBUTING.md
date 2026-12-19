# Contributing

Thanks for helping pastors and teachers catch a bad folio before it is printed.

## Setup

Python 3.10 or newer.

```bash
python -m pip install -e ".[dev]"
pytest
```

`pytest` runs the unit suite and skips tests marked `live`. Those tests call `https://www.sefaria.org` and run only when you ask:

```bash
SEFARIA_LIVE=1 pytest -m live --override-ini='addopts='
```

Please keep new Sefaria tests on the mocked client unless the point is to notice a real API change. The name API (`/api/name/{query}`) decides whether a reference exists. A texts response of HTTP 200 is not enough: Sefaria can clamp `Chullin 999a` to a real folio.

## What to change where

- Book names, aliases, and verse counts: `scripture_verify/canon.py`. Protestant totals are 23,145 Old Testament verses and 7,958 New Testament verses. `3 John` allows 15 verses. Say so in the README if you change an acceptance exception.
- Quotation share and copyright notices: `scripture_verify/compliance.py`.
- Talmud, midrash, commentary, and Targum detection, plus the HTTP client: `scripture_verify/sefaria.py`.
- Strong's ranges and gloss matching: `scripture_verify/strongs.py` and `scripture_verify/lexicon_data.py`.
- CLI flags: `scripture_verify/cli.py`. Update the README examples in the same change.

Do not copy Strong's definition sentences or other ShareAlike lexicon prose into this MIT-licensed tree. Headwords in `lexicon_data.py` are identified in that file. Glosses added there should be short original labels.

## Pull requests

Add or adjust a pytest when you change parsing, exit codes, or the Sefaria client. Run `pytest` before opening the request. The sample manuscript `examples/sample-study.md` is supposed to fail `--strict`. `examples/clean-note.md` is supposed to pass. If you edit either file, keep that split and update the tests that name specific findings.

Cache files (`.scripture-verify-cache.json`) and virtualenvs stay out of git.

## Scope

This project is a library and a CLI. Please don't add a web app, a hosted service, or a deploy pipeline for a site.
