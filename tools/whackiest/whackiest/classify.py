"""Rule-based classification of staged changes into wHACKiest categories.

Each changed file gets scores from its path (strong signals: a test file is testing, a
Markdown file is documentation) and from the lines it adds (weaker signals: new functions
suggest a feature, a cache suggests performance, a guard clause suggests a fix). Scores are
weighted by the size of the change and summed. The top category becomes the prefix; close
runners-up are reported as secondary categories, and clearly separate groups of files are
reported as a suggested split.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .conventions import PREFIXES, SUBJECT_MAX, VERBS
from .gitio import FileChange

DOC_EXT = {".md", ".mdx", ".rst", ".txt", ".adoc"}
UI_EXT = {".css", ".scss", ".sass", ".less", ".html", ".svg", ".vue", ".svelte"}
COMPONENT_EXT = {".tsx", ".jsx"}
SOURCE_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", ".c", ".cc",
              ".cpp", ".h", ".swift", ".scala", ".sql", ".sh", ".vue", ".svelte", ".dart", ".ex", ".exs"}
CONFIG_NAMES = {"dockerfile", "makefile", "compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml",
                "package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "go.mod", "cargo.toml",
                "tsconfig.json", "next.config.ts", "next.config.js", "vite.config.ts", "alembic.ini", "render.yaml",
                ".gitignore", ".gitattributes", "eslint.config.mjs", "postcss.config.mjs"}

PATH_RULES: List[Tuple[str, re.Pattern]] = [
    ("checkpoint", re.compile(r"(^|/)(tests?|__tests__|specs?|e2e)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|(^|/)conftest\.py$")),
    ("experiment", re.compile(r"(^|/)(experiments?|sandbox|prototypes?|playground|scratch|poc|spikes?)/", re.I)),
    ("brainwave", re.compile(r"(^|/)(models?|ml|training|train|inference|prompts?|datasets?|notebooks?)/|\.(ipynb|onnx|pt|pth|h5|pkl|safetensors)$", re.I)),
    ("blueprint", re.compile(r"(^|/)(\.github/workflows|migrations?|infra|deploy|docker)/|\.(ya?ml|toml|ini|cfg)$", re.I)),
    ("polish", re.compile(r"(^|/)(components?|pages|views|ui|styles?|themes?|layouts?)/|\.(css|scss|sass|less|svg)$", re.I)),
]

CONTENT_RULES: Dict[str, re.Pattern] = {
    "whack": re.compile(r"^\s*(async\s+)?def \w+|^\s*class \w+|@(app|router|bp|api)\.(get|post|put|patch|delete|route)\b|"
                        r"^\s*export (default )?(async )?(function|const|class) \w+|^\s*(pub )?fn \w+|^\s*func \w+|"
                        r"\b(router|app)\.(get|post|put|delete)\(|@mcp\.tool|add_parser\("),
    "unbreak": re.compile(r"\b(fix(es|ed)?|bug|workaround|regression|off[- ]by[- ]one|race condition|crash(es)?|handle[sd]?)\b|"
                          r"\bis None\b|\bis not None\b|\?\.|\?\?|^\s*(try:|except\b|catch\s*\(|finally\b)|\braise \w+Error|"
                          r"if\s*\(?\s*!|\bif not \w+", re.I),
    "tune": re.compile(r"\b(lru_cache|functools\.cache|memo(ize|ization)?|useMemo|useCallback|cache[sd]?|caching|debounce|"
                       r"throttle|batch(ed|ing)?|prefetch|lazy|pool(ing)?|vectori[sz]e|index(ed|es)?|optimi[sz]e[sd]?|faster|"
                       r"perf(ormance)?|O\(n|asyncio\.gather|Promise\.all)\b", re.I),
    "brainwave": re.compile(r"^\s*(import|from) (torch|tensorflow|keras|sklearn|transformers|anthropic|openai|langchain|"
                            r"xgboost|lightgbm|sentence_transformers|datasets|jax|onnx)\b|"
                            r"\b(model\.(fit|predict|train|eval)|embedding|fine[- ]?tun|inference|classifier|llm|prompt)\b", re.I),
    "polish": re.compile(r"className=|\bstyle=|aria-|\b(tailwind|hover:|dark:|flex|grid|padding|margin|color|font|layout|"
                         r"animation|transition|tooltip|modal|toast|button)\b", re.I),
    "scribble": re.compile(r"^\s*(#|//|/\*|\*|\"\"\"|''')"),
}

TIE_ORDER = list(PREFIXES)
ML_IMPORT = re.compile(r"^\s*(import|from) (torch|tensorflow|keras|sklearn|transformers|xgboost|lightgbm|"
                       r"sentence_transformers|jax|onnxruntime)\b")


@dataclass
class Classification:
    prefix: str
    description: str
    scores: Dict[str, float]
    secondary: List[Tuple[str, str]] = field(default_factory=list)  # (prefix, reason)
    confidence: str = "high"  # high | medium | low
    split: List[Tuple[str, List[str]]] = field(default_factory=list)  # suggested separate commits
    body: str = ""
    source: str = "rules"  # rules | claude
    files: List[str] = field(default_factory=list)

    @property
    def header(self) -> str:
        return f"{self.prefix}: {self.description}"

    @property
    def ambiguous(self) -> bool:
        return self.confidence != "high" or bool(self.secondary)

    def to_dict(self) -> dict:
        return {"prefix": self.prefix, "description": self.description, "header": self.header, "body": self.body,
                "scores": {k: round(v, 2) for k, v in self.scores.items()}, "confidence": self.confidence,
                "secondary": [{"prefix": p, "reason": r} for p, r in self.secondary],
                "split": [{"prefix": p, "files": f} for p, f in self.split], "source": self.source, "files": self.files}

    @classmethod
    def from_dict(cls, data: dict) -> "Classification":
        return cls(prefix=data["prefix"], description=data["description"], scores=data.get("scores", {}),
                   secondary=[(s["prefix"], s["reason"]) for s in data.get("secondary", [])],
                   confidence=data.get("confidence", "high"), split=[(s["prefix"], s["files"]) for s in data.get("split", [])],
                   body=data.get("body", ""), source=data.get("source", "rules"), files=data.get("files", []))


def _ext(path: str) -> str:
    name = os.path.basename(path).lower()
    return "" if name.startswith(".") and name.count(".") == 1 else os.path.splitext(name)[1]


def file_scores(change: FileChange) -> Dict[str, float]:
    """Scores for one file, before weighting by size."""
    path, name, ext = change.path, os.path.basename(change.path).lower(), _ext(change.path)
    scores: Dict[str, float] = {p: 0.0 for p in PREFIXES}

    # Documentation and tests are decided by the path alone.
    named_doc = name.startswith(("readme", "changelog", "contributing", "license")) and ext in DOC_EXT | {""}
    if ext in DOC_EXT or named_doc or (path.startswith("docs/") and ext not in SOURCE_EXT):
        scores["scribble"] += 6
        return scores
    for prefix, pattern in PATH_RULES:
        if pattern.search(path):
            scores[prefix] += 4 if prefix == "checkpoint" else 3
    if scores["checkpoint"]:
        return scores
    if name in CONFIG_NAMES:
        scores["blueprint"] += 3
    if ext in UI_EXT:
        scores["polish"] += 3
    elif ext in COMPONENT_EXT:
        scores["polish"] += 1.5
    if change.status == "R":
        scores["blueprint"] += 4 if not change.added and not change.removed else 2
    if change.status == "D":
        scores["blueprint"] += 2

    added = [line for line in change.added if line.strip()]
    removed = [line for line in change.removed if line.strip()]
    if added and all(CONTENT_RULES["scribble"].match(line) for line in added) and \
            all(CONTENT_RULES["scribble"].match(line) for line in removed):
        scores["scribble"] += 4  # only comments or docstrings changed
        return scores
    for prefix, pattern in CONTENT_RULES.items():
        # A new file can't fix a bug or speed up existing code; those signals only count on edits.
        if prefix == "scribble" or (change.status == "A" and prefix in ("unbreak", "tune")):
            continue
        hits = sum(1 for line in added if pattern.search(line))
        if prefix == "unbreak":
            # A fix usually replaces a few lines; a feature mostly adds them.
            hits += sum(0.5 for line in removed if pattern.search(line))
        if hits:
            scores[prefix] += min(3.0, 1.0 + math.log2(1 + hits) * 0.8)

    # Importing an ML library or working in an experiments folder says more than "a new file".
    ml_import = any(ML_IMPORT.match(line) for line in added)
    if ml_import:
        scores["brainwave"] += 4
    specific = ml_import or scores["experiment"] > 0 or scores["brainwave"] > 0
    if ext in SOURCE_EXT and change.status == "A" and not specific:
        scores["whack"] += 3
    elif ext in SOURCE_EXT and change.status == "M":
        if removed and len(added) <= 2 * len(removed) and len(added) + len(removed) <= 30:
            scores["unbreak"] += 1.5  # small edit replacing existing lines
        elif len(added) > 2 * max(1, len(removed)):
            scores["whack"] += 1.0
        # Large, balanced rewrites of existing code read as restructuring.
        if len(added) > 40 and len(removed) > 40 and 0.6 < len(added) / len(removed) < 1.6:
            scores["blueprint"] += 2
    return scores


def classify(changes: List[FileChange]) -> Optional[Classification]:
    changes = [c for c in changes if c.path]
    if not changes:
        return None
    totals: Dict[str, float] = {p: 0.0 for p in PREFIXES}
    per_file: List[Tuple[FileChange, str, float]] = []
    for change in changes:
        scores = file_scores(change)
        weight = math.sqrt(max(1, change.size)) if not change.binary else 1.0
        for prefix, score in scores.items():
            totals[prefix] += score * weight
        best = _best(scores)
        per_file.append((change, best, max(scores.values()) * weight))

    ranked = sorted(totals.items(), key=lambda item: (-item[1], TIE_ORDER.index(item[0])))
    top, top_score = ranked[0]
    if top_score <= 0:
        top, top_score = "whack", 1.0
    total = sum(v for v in totals.values() if v > 0) or 1.0
    share = top_score / total
    runner = ranked[1][1] if len(ranked) > 1 else 0
    confidence = "high" if share >= 0.55 and runner < 0.6 * top_score else "medium" if share >= 0.35 else "low"

    groups: Dict[str, List[str]] = {}
    weights: Dict[str, float] = {}
    for change, best, weight in per_file:
        groups.setdefault(best, []).append(change.path)
        weights[best] = weights.get(best, 0) + weight
    secondary = []
    for prefix, score in ranked[1:]:
        if score >= 0.5 * top_score and score > 0:
            files = groups.get(prefix, [])
            reason = f"{len(files)} file{'s' if len(files) != 1 else ''} read as {PREFIXES[prefix].lower()}" if files \
                else f"the changed lines also look like {PREFIXES[prefix].lower()}"
            secondary.append((prefix, reason))
    file_total = sum(weights.values()) or 1.0
    split = [(p, sorted(f)) for p, f in groups.items() if weights[p] / file_total >= 0.25]
    split = sorted(split, key=lambda item: -weights[item[0]]) if len(split) > 1 else []

    primary_files = [c for c, best, _ in per_file if best == top] or changes
    result = Classification(prefix=top, description=describe(top, primary_files, changes), scores=totals,
                            secondary=secondary[:3], confidence=confidence, split=split,
                            files=[c.path for c in changes])
    result.body = body(result, changes)
    return result


def _best(scores: Dict[str, float]) -> str:
    return sorted(scores.items(), key=lambda item: (-item[1], TIE_ORDER.index(item[0])))[0][0] if any(scores.values()) else "whack"


def _words(identifier: str) -> str:
    identifier = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    return re.sub(r"[_\-.]+", " ", identifier).strip().lower()


SYMBOL = re.compile(r"(?:def|class|function|const|fn|func)\s+([A-Za-z_][A-Za-z0-9_]*)|@(?:app|router)\.\w+\(\"([^\"]+)\"")


def _topic(change: FileChange) -> str:
    stem = os.path.splitext(os.path.basename(change.path))[0]
    if stem in ("index", "page", "route", "__init__", "main", "mod", "layout") or re.fullmatch(r"\[.*\]", stem):
        parts = [p for p in change.path.split("/")[:-1] if not re.fullmatch(r"\[.*\]|\(.*\)", p)]
        stem = parts[-1] if parts else stem
    return _words(stem.replace("test_", "").replace("_test", ""))


def describe(prefix: str, primary: List[FileChange], every: List[FileChange]) -> str:
    """A short, imperative description from what actually changed."""
    verb = VERBS[prefix]
    symbols: List[str] = []
    if prefix in ("whack", "brainwave", "experiment"):
        for change in primary:
            for line in change.added:
                match = SYMBOL.search(line)
                if match:
                    name = match.group(1) or match.group(2).strip("/").split("/")[-1]
                    if name and not name.startswith("_") and _words(name) not in symbols:
                        symbols.append(_words(name))
    topics: List[str] = []
    for change in sorted(primary, key=lambda c: -c.size):
        topic = _topic(change)
        if topic and topic not in topics:
            topics.append(topic)

    if prefix == "scribble":
        verb = "add" if all(c.status == "A" for c in primary) else "update"
    elif prefix == "checkpoint":
        verb = "add tests for" if any(c.status == "A" for c in primary) else "update tests for"
    elif prefix == "blueprint" and all(c.status == "R" for c in primary):
        verb = "move"
    elif prefix == "blueprint" and all(os.path.basename(c.path).lower() in CONFIG_NAMES or _ext(c.path) in {".yml", ".yaml", ".toml"} for c in primary):
        verb = "update"
    elif prefix == "unbreak":
        verb = "fix"

    if all(c.status == "A" for c in primary) and prefix not in ("unbreak", "tune", "checkpoint"):
        verb = "add"
    area = _common_area(primary)
    if len(primary) >= 3 and area:
        subject = area  # a batch of files in one place is described by that place
    elif symbols and len(symbols) <= 3:
        subject = _join(symbols, len(symbols))
    else:
        subject = _join(topics[:2], len(topics))
    if prefix == "unbreak" and subject:
        subject = f"{subject} handling" if len(topics) == 1 and not symbols else subject
    if prefix == "polish" and subject and not subject.endswith(("page", "pages", "layout", "styles")):
        subject = f"{subject} ui"
    text = f"{verb} {subject}".strip() if subject else f"{verb} {len(every)} files"
    limit = SUBJECT_MAX - len(prefix) - 2
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _common_area(changes: List[FileChange]) -> str:
    """The deepest folder all the files share, in words ("tools/whackiest/whackiest" -> "whackiest")."""
    dirs = [c.path.split("/")[:-1] for c in changes]
    common: List[str] = []
    for parts in zip(*dirs):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    generic = {"src", "lib", "app", "tools", "packages", "components", "pages", ".github", "workflows", "docs", "tests"}
    words: List[str] = []
    for part in reversed(common):
        word = _words(part)
        if part.lower() not in generic and word not in words:
            words.insert(0, word)
        if len(words) == 1:
            break
    return " ".join(words)


def _join(items: List[str], total: int) -> str:
    if not items:
        return ""
    if total > len(items):
        return f"{', '.join(items)} and {total - len(items)} more"
    return " and ".join(items)


def body(result: Classification, changes: List[FileChange]) -> str:
    lines = []
    for change in sorted(changes, key=lambda c: -c.size)[:8]:
        kind = {"A": "add", "D": "remove", "R": f"move from {change.old_path}"}.get(change.status, "update")
        lines.append(f"- {kind} {change.path} (+{len(change.added)}/-{len(change.removed)})")
    if len(changes) > 8:
        lines.append(f"- and {len(changes) - 8} more files")
    if result.secondary:
        lines.append("")
        lines.append("Also: " + "; ".join(f"{p} ({r})" for p, r in result.secondary))
    return "\n".join(lines)
