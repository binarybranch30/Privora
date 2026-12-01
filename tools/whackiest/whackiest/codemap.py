"""What the product's code says it does.

Python is read through its syntax tree, not with patterns: each module's docstring says what the
module is for, each route handler and MCP tool carries its own title or docstring, and argparse
subcommands carry their help text. Other languages fall back to patterns for routes. Developer
tooling, tests, scripts and migrations are kept apart from the product so a repository's tooling is
never presented as one of its features.
"""
from __future__ import annotations

import ast
import fnmatch
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

# Paths that support the product rather than being it.
NOT_PRODUCT = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e|tools|scripts|migrations|docs|examples?|benchmarks?|\.github|"
                         r"fixtures?|__fixtures__|samples?|testdata|test_data|mocks?|seed_data|"
                         r"node_modules|vendor|dist|build|\.venv|venv)/|(^|/)(test_[^/]*|[^/]*_test\.\w+|conftest\.py|"
                         r"[^/]*\.(test|spec)\.\w+|setup\.py|noxfile\.py)$")
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "route", "api_route", "websocket"}


@dataclass
class Endpoint:
    method: str
    path: str
    handler: str
    summary: str
    file: str


@dataclass
class Tool:
    name: str
    title: str
    server: str
    file: str


@dataclass
class Command:
    name: str
    help: str
    invocation: str
    file: str


@dataclass
class Component:
    path: str
    summary: str


@dataclass
class CodeMap:
    endpoints: List[Endpoint] = field(default_factory=list)
    tools: List[Tool] = field(default_factory=list)
    commands: List[Command] = field(default_factory=list)
    components: List[Component] = field(default_factory=list)
    servers: Dict[str, str] = field(default_factory=dict)  # server name -> what its module says it is

    def as_dict(self) -> dict:
        return {k: [asdict(x) for x in v] if isinstance(v, list) else v for k, v in self.__dict__.items()}


def is_product(path: str, config: Optional[dict] = None) -> bool:
    config = config or {}
    if any(fnmatch.fnmatch(path, pattern) or path.startswith(pattern.rstrip("*")) for pattern in config.get("include", [])):
        return True
    if any(fnmatch.fnmatch(path, pattern) or path.startswith(pattern.rstrip("*")) for pattern in config.get("exclude", [])):
        return False
    return not NOT_PRODUCT.search(path)


def first_sentence(text: Optional[str]) -> str:
    if not text:
        return ""
    text = " ".join(text.strip().split("\n\n")[0].split())
    match = re.match(r"(.+?[.!?])(\s|$)", text)
    sentence = (match.group(1) if match else text).strip()
    return sentence[:200]


def _const(node) -> Optional[str]:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _keyword(call: ast.Call, name: str) -> Optional[str]:
    for keyword in call.keywords:
        if keyword.arg == name:
            return _const(keyword.value)
    return None


def _module_name(path: str) -> str:
    return re.sub(r"(/__init__)?\.py$", "", path).replace("/", ".")


def scan_python(path: str, source: str) -> CodeMap:
    found = CodeMap()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return found
    summary = first_sentence(ast.get_docstring(tree))
    if summary:
        found.components.append(Component(path, summary))

    server = ""
    has_main = any(isinstance(node, ast.If) and "__main__" in ast.dump(node.test) for node in tree.body)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            if name in ("FastMCP", "Server", "McpServer") and node.args and _const(node.args[0]) and not server:
                server = _const(node.args[0])
                found.servers[server] = summary
            if name == "add_parser" and node.args and _const(node.args[0]):
                command = _const(node.args[0])
                invocation = f"python -m {_module_name(path)} {command}" if has_main else command
                found.commands.append(Command(command, _keyword(node, "help") or "", invocation, path))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        doc = first_sentence(ast.get_docstring(node))
        for decorator in node.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            func = call.func if call else decorator
            if not isinstance(func, ast.Attribute):
                continue
            if func.attr in ROUTE_METHODS and call and call.args and _const(call.args[0]):
                route = _const(call.args[0])
                method = func.attr.upper() if func.attr not in ("route", "api_route") else "ANY"
                found.endpoints.append(Endpoint(method, route, node.name, doc, path))
            elif func.attr == "tool":
                title = (call and (_keyword(call, "title") or _keyword(call, "description"))) or doc
                found.tools.append(Tool((call and _keyword(call, "name")) or node.name, title or "", server or _module_name(path), path))
            elif func.attr == "command" and call is not None:
                found.commands.append(Command((call.args and _const(call.args[0])) or node.name.replace("_", "-"), doc,
                                              node.name, path))
    return found


JS_ROUTE = re.compile(r"\b(?:app|router|server)\.(get|post|put|patch|delete)\(\s*[\"'`]([^\"'`]+)")
GO_ROUTE = re.compile(r"\.(?:HandleFunc|Handle|GET|POST|PUT|PATCH|DELETE)\(\s*\"([^\"]+)\"")


def scan_other(path: str, source: str) -> CodeMap:
    found = CodeMap()
    for method, route in JS_ROUTE.findall(source):
        found.endpoints.append(Endpoint(method.upper(), route, "", "", path))
    for route in GO_ROUTE.findall(source):
        found.endpoints.append(Endpoint("ANY", route, "", "", path))
    return found


def build(root: str, files: List[str], config: Optional[dict] = None, limit: int = 600) -> CodeMap:
    result = CodeMap()
    scanned = 0
    for path in files:
        if not is_product(path, config):
            continue
        ext = os.path.splitext(path)[1]
        if ext not in (".py", ".js", ".mjs", ".ts", ".go") or scanned >= limit:
            continue
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as handle:
                source = handle.read(500_000)
        except OSError:
            continue
        scanned += 1
        part = scan_python(path, source) if ext == ".py" else scan_other(path, source)
        result.endpoints += part.endpoints
        result.tools += part.tools
        result.commands += part.commands
        result.components += part.components
        result.servers.update(part.servers)
    result.endpoints.sort(key=lambda e: (e.path, e.method))
    return result


# ------------------------------------------------------------ presentation helpers

def humanize(identifier: str) -> str:
    identifier = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    return re.sub(r"[_\-]+", " ", identifier).strip().lower()


def api_areas(endpoints: List[Endpoint]) -> List[Tuple[str, List[Endpoint]]]:
    """Endpoints grouped by the first path segment after an optional /api prefix, largest first."""
    groups: Dict[str, List[Endpoint]] = {}
    for endpoint in endpoints:
        parts = [p for p in endpoint.path.split("/") if p]
        if parts and parts[0] == "api":
            parts = parts[1:]
        if not parts or parts[0] in ("health", "healthz", "ready", "metrics"):
            continue
        key = "/" + "/".join(([endpoint.path.split("/")[1]] if endpoint.path.startswith("/api/") else []) + parts[:1])
        groups.setdefault(key, []).append(endpoint)
    return sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))


def describe_area(area: str, endpoints: List[Endpoint], components: List[Component]) -> str:
    """The actions an area offers, plus what the module of the same name says it is (if there is one).

    A docstring of one handler doesn't describe its whole area, so it is only used when the area has
    a single endpoint."""
    actions = []
    for endpoint in endpoints:
        word = humanize(endpoint.handler) if endpoint.handler else f"{endpoint.method} {endpoint.path}"
        if word not in actions:
            actions.append(word)
    text = ", ".join(actions[:6]) + (f" and {len(actions) - 6} more" if len(actions) > 6 else "")
    stem = area.rstrip("/").split("/")[-1].lower()
    names = {stem, stem.rstrip("s"), stem + "s"}
    module = next((c.summary for c in components
                   if os.path.splitext(os.path.basename(c.path))[0].lower() in names and not c.path.endswith("__init__.py")), "")
    about = module or (endpoints[0].summary if len(endpoints) == 1 else "")
    return f"{text}. {about}" if about else text


def by_app(endpoints: List[Endpoint]) -> List[Tuple[str, List[Endpoint]]]:
    """Endpoints grouped by the file that serves them, largest first."""
    groups: Dict[str, List[Endpoint]] = {}
    for endpoint in endpoints:
        groups.setdefault(endpoint.file, []).append(endpoint)
    return sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))


def doc_outline(text: str, limit: int = 8) -> List[Tuple[str, str]]:
    """Each second-level heading of a Markdown document with the first sentence written under it."""
    outline = []
    for match in re.finditer(r"^##\s+(.+?)\s*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S):
        heading, body = match.group(1).strip(), match.group(2)
        paragraph = ""
        for block in re.split(r"\n\s*\n", body):
            block = block.strip()
            if block and not block.startswith(("#", "|", "```", "<", "!")):
                paragraph = re.sub(r"^[-*]\s+", "", block)
                break
        plain = re.sub(r"[*_`]|\[([^\]]+)\]\([^)]*\)", r"\1", paragraph)
        outline.append((heading, first_sentence(plain)))
        if len(outline) >= limit:
            break
    return outline
