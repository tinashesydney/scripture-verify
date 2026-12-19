# Changelog

## 3.0.0

- `osf hash --write` validates the whole document, encodes the rewrite, and replaces the file atomically. A failure leaves the original bytes, length, and mode unchanged. Pretty JSON is kept when it fits in the 5,000,000 byte limit; otherwise the compact form is used. A successful rewrite passes `osf validate --verify-hash`, and repeating it produces the same bytes.
- `osf verify` runs the same structural checks as `osf validate --verify-hash` before citation checks. Malformed JSON, missing fields, duplicate keys, excess depth, duplicate ids, dangling references, non-portable numbers, and a content-hash mismatch exit 3.
- `osf validate`, `osf hash`, and `osf verify` use exit 3 for `SV601` and `SV603`–`SV605`. `osf hash` exits 0 when it prints a digest for a document whose only defect is `SV602` or `SV606`. `--fail-on never` does not hide a structural failure or a failed rewrite.
- Publisher `permissions_status` stays `not_checked` unless a manuscript compliance check ran. Passage bounds and rabbinic citations do not mark it `pass`. An empty audit directory has no passing dimension. `SV608` says to update only the dimensions this run graded.
- Structured Strong's fields must match a complete `H` or `G` identifier. Oversized digit runs, internal spaces, and the existing Greek denylist fail instead of being ignored.
- Project configuration is parsed with `tomllib` (`tomli` on Python 3.10). It cannot set `write`, unknown keys and invalid types are errors, and an explicit `--strict` is not weakened by a configured `fail-on`.
- The MCP stdio parser rejects duplicate JSON object keys. Optional `source_url` values must be omitted rather than set to an empty string, and Unicode spaces that JavaScript treats as whitespace fail the URL pattern.
- `SV604` is documented as one global id namespace, including the study id and extension objects. `SV603` remains collection-scoped.
- RFC 8785 key order is covered for a supplementary-plane key beside U+FB33. Integral floats outside ±(2^53−1) are `SV605`.
- The release workflow builds on a version tag and publishes only from a manual dispatch. The build job no longer requests `actions: write`.

OSF v1 documents that were valid under 2.5.0 stay valid. Empty optional URLs were already invalid.
