"""Optional Claude assistance. Everything here returns None on any problem, and callers fall
back to the rule-based result, so the hooks and the Action work without a key or network."""
from __future__ import annotations

import json
import os
import sys
from typing import List, Optional

from .conventions import PREFIXES, SUBJECT_MAX

MODEL = os.environ.get("WHACKIEST_MODEL", "claude-opus-5-5")
MAX_DIFF_CHARS = 60_000


def enabled() -> bool:
    if os.environ.get("WHACKIEST_AI", "1").lower() in ("0", "false", "no", "off"):
        return False
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            or os.path.isdir(os.path.expanduser("~/.config/anthropic"))):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def _call(system: str, prompt: str, schema: dict, *, effort: str, max_tokens: int, timeout: float) -> Optional[dict]:
    """One structured-output request. Returns the parsed JSON object, or None."""
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic(timeout=timeout, max_retries=1)
    request = dict(model=MODEL, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": prompt}],
                   output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}})
    try:
        try:
            # Server-side fallback: if the model declines, the API retries on a fallback model in the same call.
            response = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)
        except TypeError:  # an SDK release without the parameter
            response = client.messages.create(**request)
    except anthropic.APIConnectionError:
        _note("Claude isn't reachable; using the rule-based result")
        return None
    except anthropic.RateLimitError:
        _note("Claude is rate limited; using the rule-based result")
        return None
    except anthropic.APIStatusError as error:
        _note(f"Claude returned {error.status_code}; using the rule-based result")
        return None
    if response.stop_reason in ("refusal", "max_tokens"):
        _note(f"Claude stopped ({response.stop_reason}); using the rule-based result")
        return None
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        return json.loads(text)
    except ValueError:
        return None


def _note(message: str) -> None:
    print(f"whackiest: {message}", file=sys.stderr)


CLASSIFY_SYSTEM = f"""You classify staged git changes for the wHACKiest commit convention and write the commit message.

Prefixes:
{chr(10).join(f"- {p}: {d}" for p, d in PREFIXES.items())}

Rules:
- Pick the one prefix that best describes the main intent of the change, judged from the code, not file names alone.
- description: imperative, lowercase start, no trailing period, specific to what changed (name the feature, bug, page or
  module), at most {SUBJECT_MAX - 12} characters. Never generic ("update files", "misc changes").
- body: 1-4 short lines explaining what changed and why it matters, plain text, no Markdown headings.
- secondary: other prefixes that genuinely apply to a meaningful part of the change, each with a short reason. Empty if none.
- confidence: high when one intent clearly dominates, medium when two are close, low when the change is mixed.
- split: when the change mixes unrelated work that would be clearer as separate commits, list each suggested commit's
  prefix and files. Empty otherwise.
A rule-based classifier's guess is included as a hint; overrule it when the code says otherwise."""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "prefix": {"type": "string", "enum": list(PREFIXES)},
        "description": {"type": "string"},
        "body": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "secondary": {"type": "array", "items": {
            "type": "object", "properties": {"prefix": {"type": "string", "enum": list(PREFIXES)}, "reason": {"type": "string"}},
            "required": ["prefix", "reason"], "additionalProperties": False}},
        "split": {"type": "array", "items": {
            "type": "object", "properties": {"prefix": {"type": "string", "enum": list(PREFIXES)},
                                             "files": {"type": "array", "items": {"type": "string"}}},
            "required": ["prefix", "files"], "additionalProperties": False}},
    },
    "required": ["prefix", "description", "body", "confidence", "secondary", "split"],
    "additionalProperties": False,
}


def classify(summary: str, patch: str, hint: dict) -> Optional[dict]:
    """Claude's classification of the staged change, validated, or None."""
    truncated = len(patch) > MAX_DIFF_CHARS
    prompt = (f"Changed files:\n{summary}\n\nRule-based hint: {json.dumps({k: hint[k] for k in ('prefix', 'description', 'scores')})}\n\n"
              + (f"The diff below is truncated to the first {MAX_DIFF_CHARS} characters of {len(patch)}.\n" if truncated else "")
              + f"<diff>\n{patch[:MAX_DIFF_CHARS]}\n</diff>")
    timeout = float(os.environ.get("WHACKIEST_TIMEOUT", "40"))
    data = _call(CLASSIFY_SYSTEM, prompt, CLASSIFY_SCHEMA, effort="low", max_tokens=4000, timeout=timeout)
    if not data or data.get("prefix") not in PREFIXES:
        return None
    description = " ".join(str(data.get("description", "")).split()).rstrip(".")
    if not description:
        return None
    limit = SUBJECT_MAX - len(data["prefix"]) - 2
    if len(description) > limit:
        description = description[: limit - 1].rsplit(" ", 1)[0] + "…"
    data["description"] = description[0].lower() + description[1:]
    return data


README_SYSTEM = """You write the project-specific part of a repository's README from facts gathered about the repository.

Write for a developer or hackathon judge seeing the project for the first time. Be concrete: name the real commands, files,
endpoints, models, datasets and workflows found in the facts. Never invent features, metrics, datasets or commands that the
facts don't support; if a section has nothing real to say, leave it out. No marketing language, no emoji, no badges.
Each section body is GitHub Markdown without a top-level heading (use ### for sub-headings if needed). Keep commands in
fenced code blocks. Do not repeat material the existing README already covers well; complement it."""

README_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["ai-ml", "fintech", "web-app", "dev-tool", "security", "other"]},
        "tagline": {"type": "string"},
        "sections": {"type": "array", "items": {
            "type": "object", "properties": {"heading": {"type": "string"}, "body": {"type": "string"}},
            "required": ["heading", "body"], "additionalProperties": False}},
    },
    "required": ["category", "tagline", "sections"],
    "additionalProperties": False,
}


def readme(facts: str, plan: List[str], existing: str) -> Optional[dict]:
    prompt = (f"Repository facts:\n{facts}\n\nSections to write for this project type, in order (skip any without real content, "
              f"and skip any the existing README already covers): {', '.join(plan)}\n\n"
              f"<existing_readme>\n{existing}\n</existing_readme>")
    timeout = float(os.environ.get("WHACKIEST_TIMEOUT", "180"))
    data = _call(README_SYSTEM, prompt, README_SCHEMA, effort="medium", max_tokens=16000, timeout=timeout)
    if not data or not isinstance(data.get("sections"), list):
        return None
    data["sections"] = [s for s in data["sections"] if s.get("heading") and s.get("body", "").strip()]
    return data if data["sections"] else None
