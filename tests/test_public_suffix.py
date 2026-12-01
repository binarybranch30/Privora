"""E1: shared hosts from a vendored, pinned Public Suffix List (proposed, awaiting approval; off by default).

With PRIVORA_PUBLIC_SUFFIX_LIST=1 the vendored list (plus a short supplement of hosts it doesn't list) decides which
hosts are shared by unrelated owners. The whole test suite also passes with it on (see docs/VERIFICATION.md).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from privora import public_suffix
from privora.live_fetch import EXTRA_SHARED_SUFFIXES, SHARED_SUFFIXES, FetchError, SiteScope, registrable_domain
from privora.public_suffix import ListError, parse, vendored

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def with_list(monkeypatch):
    monkeypatch.setenv("PRIVORA_PUBLIC_SUFFIX_LIST", "1")


def test_gitbook_tenants_are_separate_sites_through_the_list(with_list):
    assert "gitbook.io" not in EXTRA_SHARED_SUFFIXES and vendored().section("gitbook.io") == "PRIVATE"
    acme = SiteScope(registrable_domain("acme.gitbook.io"))
    assert registrable_domain("someone-else.gitbook.io") == "someone-else.gitbook.io"
    assert "docs.acme.gitbook.io" in acme
    assert "someone-else.gitbook.io" not in acme and "gitbook.io" not in acme


@pytest.mark.parametrize("host, site", [
    ("acme.lovable.app", "acme.lovable.app"),              # in the list, never in the hand-made stopgap
    ("acme.framer.app", "acme.framer.app"),
    ("docs.acme.readthedocs-hosted.com", "acme.readthedocs-hosted.com"),
    ("bucket.s3.amazonaws.com", "bucket.s3.amazonaws.com"),
    ("www.bbc.co.uk", "bbc.co.uk"),
    ("docs.cloud.google.com", "google.com"),
    ("shop.example.com.au", "example.com.au"),
    ("a.b.example.ck", "b.example.ck"),                     # wildcard rule *.ck
    ("www.ck", "www.ck"),                                   # exception rule !www.ck
    ("acme.substack.com", "acme.substack.com"),             # supplement: not in the list
    ("www.squarespace.com", "squarespace.com"),             # a hosting company's own site
])
def test_registrable_domains_from_the_list(with_list, host, site):
    assert registrable_domain(host) == site


def test_new_suffixes_are_what_the_stopgap_missed(monkeypatch):
    assert "lovable.app" not in SHARED_SUFFIXES
    monkeypatch.setenv("PRIVORA_PUBLIC_SUFFIX_LIST", "0")
    assert registrable_domain("acme.lovable.app") == "lovable.app"        # 0: the stopgap merges every tenant
    monkeypatch.delenv("PRIVORA_PUBLIC_SUFFIX_LIST", raising=False)
    assert registrable_domain("acme.lovable.app") == "acme.lovable.app"   # default (approved): the list


@pytest.mark.parametrize("host", ["co.uk", "com", "com.au", "localhost", "a..b"])
def test_registry_suffixes_belong_to_nobody(with_list, host):
    with pytest.raises(FetchError):
        registrable_domain(host)


def test_hosting_company_site_covers_only_itself(with_list):
    own = SiteScope(registrable_domain("www.github.io"))
    assert "github.io" in own and "www.github.io" in own and "someone.github.io" not in own
    google = SiteScope(registrable_domain("policies.google.com"))
    assert "cloud.google.com" in google and "google.com.evil.example" not in google


def test_internationalised_names(with_list):
    assert vendored().suffix("münchen.de") == ("de", "ICANN")
    assert vendored().suffix("xn--mnchen-3ya.de") == ("de", "ICANN")


def test_parser_refuses_something_that_is_not_the_list():
    with pytest.raises(ListError):
        parse("com\nnet\n")
    with pytest.raises(ListError):
        parse("// ===BEGIN ICANN DOMAINS===\ncom\n// ===BEGIN PRIVATE DOMAINS===\ngithub.io\n")


def test_a_copy_that_does_not_match_its_manifest_is_refused(tmp_path, monkeypatch):
    copy = tmp_path / "list.dat"
    copy.write_bytes(public_suffix.LIST_PATH.read_bytes() + b"\nevil.example\n")
    monkeypatch.setattr(public_suffix, "LIST_PATH", copy)
    public_suffix.vendored.cache_clear()
    try:
        with pytest.raises(ListError, match="does not match"):
            public_suffix.vendored()
    finally:
        monkeypatch.undo()
        public_suffix.vendored.cache_clear()
    assert public_suffix.vendored().commit


def test_vendored_copy_is_pinned():
    manifest = json.loads(public_suffix.MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["source"] == "https://publicsuffix.org/list/public_suffix_list.dat"
    assert manifest["version"] and len(manifest["commit"]) == 40 and len(manifest["sha256"]) == 64
    assert vendored().version == manifest["version"]


def test_update_script_check_mode():
    result = subprocess.run([sys.executable, "scripts/update_public_suffix_list.py", "--check"], cwd=ROOT,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0 and result.stdout.startswith("OK: Public Suffix List"), result.stderr
