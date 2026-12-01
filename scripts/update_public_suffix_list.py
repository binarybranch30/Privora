"""Refresh Privora's pinned copy of the Public Suffix List (E1, proposed, awaiting approval).

    python scripts/update_public_suffix_list.py           # download, check, show what changed, write
    python scripts/update_public_suffix_list.py --check   # verify the vendored copy against its manifest

Downloads https://publicsuffix.org/list/public_suffix_list.dat (the only URL the list's maintainers support),
refuses anything that doesn't parse as the list or drops a well-known suffix, then writes the list and its manifest
(version, upstream commit, SHA-256) together. Review and commit the change like any other.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from privora.public_suffix import LIST_PATH, MANIFEST_PATH, ListError, header, parse, vendored  # noqa: E402

SOURCE = "https://publicsuffix.org/list/public_suffix_list.dat"
MAX_BYTES = 2_000_000
# Suffixes Privora's tests and scoping rely on; a list without them is refused.
REQUIRED = ("com", "co.uk", "com.au", "github.io", "gitbook.io", "vercel.app", "s3.amazonaws.com", "myshopify.com")


def manifest_for(data, text):
    return {"source": SOURCE, "version": header(text, "VERSION"), "commit": header(text, "COMMIT"),
            "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only verify the vendored copy")
    args = parser.parse_args()
    if args.check:
        current = vendored()
        print(f"OK: Public Suffix List {current.version} (commit {current.commit[:12]}), "
              f"{len(current.rules) + len(current.wildcards)} rules")
        return 0
    response = httpx.get(SOURCE, timeout=60, follow_redirects=False)
    response.raise_for_status()
    data = response.content
    if len(data) > MAX_BYTES:
        raise ListError("Download is larger than expected")
    text = data.decode("utf-8")
    fresh = parse(text, version=header(text, "VERSION"), commit=header(text, "COMMIT"))
    missing = [name for name in REQUIRED if fresh.section(name) is None]
    if missing:
        raise ListError(f"The downloaded list no longer has {missing}; not updating")
    old = vendored() if LIST_PATH.exists() and MANIFEST_PATH.exists() else None
    if old:
        before, after = set(old.rules) | set(old.wildcards), set(fresh.rules) | set(fresh.wildcards)
        print(f"{old.version} -> {fresh.version}: {len(after - before)} added, {len(before - after)} removed")
    LIST_PATH.write_bytes(data)
    MANIFEST_PATH.write_text(json.dumps(manifest_for(data, text), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {LIST_PATH.name} {fresh.version} (commit {fresh.commit[:12]}). Run the tests, then commit both files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
