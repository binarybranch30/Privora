"""The Public Suffix List (E1, proposed, awaiting approval): which hosts are shared by many unrelated owners.

A vendored, pinned copy lives in `privora/data/public_suffix_list.dat`; `privora/data/public_suffix_list.json` records
its version, upstream commit and SHA-256, and `scripts/update_public_suffix_list.py` replaces both. The copy is checked
against that digest when it is loaded, so an edited or truncated file is refused rather than silently trusted.

Rules follow https://publicsuffix.org/list/: normal rules, wildcards (`*.ck`) and exceptions (`!www.ck`); the longest
matching rule wins, an exception beats a wildcard, and a name no rule matches has its last label as its suffix.
Rules in the ICANN section are country and generic registries (`co.uk`); rules in the PRIVATE section are hosting
companies that give each customer a subdomain (`github.io`, `gitbook.io`).
"""
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
LIST_PATH = DATA / "public_suffix_list.dat"
MANIFEST_PATH = DATA / "public_suffix_list.json"


class ListError(ValueError):
    pass


@dataclass(frozen=True)
class SuffixList:
    rules: dict            # rule (ASCII, lowercase, without "*." or "!") -> section, for plain rules
    wildcards: dict        # "ck" for "*.ck" -> section
    exceptions: dict       # "www.ck" for "!www.ck" -> section
    version: str = ""
    commit: str = ""

    def suffix(self, host):
        """(public suffix, section) for a host; section is "ICANN", "PRIVATE" or "DEFAULT" (no rule matched)."""
        labels = _ascii(host).split(".")
        best = None
        for size in range(1, len(labels) + 1):
            name = ".".join(labels[-size:])
            if name in self.exceptions:
                # An exception rule's suffix is the rule minus its leftmost label, and it always wins.
                return ".".join(labels[-size + 1:]), self.exceptions[name]
            if name in self.rules:
                best = (name, self.rules[name])
            parent = ".".join(labels[-size + 1:]) if size > 1 else None
            if parent is not None and parent in self.wildcards:
                best = (name, self.wildcards[parent])
        return best or (labels[-1], "DEFAULT")

    def is_suffix(self, host):
        """Whether the host is itself a public suffix (nobody registers it as their own site)."""
        name = _ascii(host)
        suffix, section = self.suffix(name)
        return suffix == name and section != "DEFAULT"

    def section(self, host):
        name = _ascii(host)
        suffix, section = self.suffix(name)
        return section if suffix == name else None


def _ascii(host):
    name = str(host).strip().lower().rstrip(".")
    try:
        return name.encode("idna").decode("ascii") if not name.isascii() else name
    except UnicodeError:
        return name


def parse(text, *, version="", commit=""):
    """Parse the list's text. Raises ListError if it doesn't look like the Public Suffix List."""
    if "===BEGIN ICANN DOMAINS===" not in text or "===BEGIN PRIVATE DOMAINS===" not in text:
        raise ListError("Not the Public Suffix List: section markers missing")
    rules, wildcards, exceptions = {}, {}, {}
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("// ===BEGIN ICANN DOMAINS==="):
            section = "ICANN"
        elif line.startswith("// ===BEGIN PRIVATE DOMAINS==="):
            section = "PRIVATE"
        elif line.startswith("// ===END"):
            section = None
        if not line or line.startswith("//") or section is None:
            continue
        rule = line.split()[0]
        target = exceptions if rule.startswith("!") else wildcards if rule.startswith("*.") else rules
        rule = rule[1:] if rule.startswith("!") else rule[2:] if rule.startswith("*.") else rule
        if "*" in rule:
            continue          # wildcards only ever appear as the leftmost label
        target[_ascii(rule)] = section
    if len(rules) < 5000 or not {"com", "co.uk", "github.io"} <= set(rules):
        raise ListError("Not the Public Suffix List: too few rules or well-known suffixes missing")
    return SuffixList(rules, wildcards, exceptions, version, commit)


def header(text, name):
    for line in text.splitlines()[:40]:
        if line.startswith(f"// {name}:"):
            return line.split(":", 1)[1].strip()
    return ""


@lru_cache(maxsize=1)
def vendored():
    """The pinned copy, verified against its manifest."""
    data = LIST_PATH.read_bytes()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if hashlib.sha256(data).hexdigest() != manifest.get("sha256"):
        raise ListError("The vendored Public Suffix List does not match its manifest; run scripts/update_public_suffix_list.py")
    text = data.decode("utf-8")
    return parse(text, version=manifest.get("version", ""), commit=manifest.get("commit", ""))
