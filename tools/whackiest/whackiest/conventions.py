"""The wHACKiest commit convention: `<prefix>: <description>`."""
from __future__ import annotations

import re

# Order matters only for breaking exact ties: the more specific intent wins.
PREFIXES = {
    "unbreak": "Bug fixes",
    "whack": "New features",
    "brainwave": "AI/ML implementations",
    "polish": "UI/UX improvements",
    "tune": "Performance improvements",
    "blueprint": "Architecture and refactoring",
    "checkpoint": "Testing and validation",
    "scribble": "Documentation",
    "experiment": "Experiments and prototypes",
}

# The verb a generated description starts with, per prefix.
VERBS = {
    "whack": "add",
    "unbreak": "fix",
    "polish": "improve",
    "brainwave": "implement",
    "experiment": "prototype",
    "blueprint": "restructure",
    "scribble": "update",
    "tune": "speed up",
    "checkpoint": "test",
}

SUBJECT_MAX = 72
HEADER = re.compile(r"^(?P<prefix>" + "|".join(PREFIXES) + r"): (?P<description>\S.*)$")

# Messages git or common workflows write that the convention doesn't apply to.
EXEMPT = re.compile(r"^(Merge |Revert \"|fixup! |squash! |amend! )")


def check(message: str) -> str | None:
    """None when the first line follows the convention; otherwise why it doesn't."""
    first = first_line(message)
    if not first:
        return "the commit message is empty"
    if EXEMPT.match(first):
        return None
    match = HEADER.match(first)
    if not match:
        prefix = first.split(":", 1)[0].strip().lower() if ":" in first else ""
        if prefix and prefix not in PREFIXES:
            return f"'{prefix}' isn't a wHACKiest prefix (use one of: {', '.join(PREFIXES)})"
        return "the first line must look like '<prefix>: <description>'"
    if len(first) > SUBJECT_MAX:
        return f"the first line is {len(first)} characters; keep it to {SUBJECT_MAX}"
    return None


def first_line(message: str) -> str:
    for line in message.splitlines():
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def strip_prefix(text: str) -> str:
    """Remove a conventional or wHACKiest-looking prefix so a description can be re-prefixed."""
    return re.sub(r"^[a-z]+(\([^)]*\))?!?:\s*", "", text.strip(), flags=re.I)
