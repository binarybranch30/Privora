"""Command line: suggest, commit, hook, check-msg, readme, install."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from typing import List, Optional

from . import ai
from .classify import Classification, classify
from .conventions import PREFIXES, SUBJECT_MAX, check, first_line, strip_prefix
from .gitio import GitError, git, git_path, root, staged_changes, staged_patch, staged_tree

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOLD, DIM, GREEN, YELLOW, RESET = ("\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[0m") if sys.stderr.isatty() else ("",) * 5


def say(message: str = "") -> None:
    print(message, file=sys.stderr)


# ------------------------------------------------------------ analysis

def suggestion(use_ai: bool = True, cache: bool = True) -> Optional[Classification]:
    """Classify what is staged. One analysis per staged tree is cached so the hooks don't repeat it."""
    try:
        tree = staged_tree()
    except GitError:
        return None
    cache_path = git_path("whackiest-suggestion.json")
    if cache and os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as handle:
                saved = json.load(handle)
            if saved.get("tree") == tree:
                return Classification.from_dict(saved["result"])
        except (OSError, ValueError, KeyError):
            pass
    changes = staged_changes()
    result = classify(changes)
    if result is None:
        return None
    if use_ai and ai.enabled():
        summary = "\n".join(f"{c.status} {c.path} (+{len(c.added)}/-{len(c.removed)})" for c in changes)
        data = ai.classify(summary, staged_patch(), result.to_dict())
        if data:
            result = Classification(prefix=data["prefix"], description=data["description"], scores=result.scores,
                                    secondary=[(s["prefix"], s["reason"]) for s in data["secondary"] if s["prefix"] != data["prefix"]][:3],
                                    confidence=data["confidence"], split=[(s["prefix"], s["files"]) for s in data["split"]],
                                    body=data["body"].strip(), source="claude", files=result.files)
    if cache:
        try:
            with open(cache_path, "w", encoding="utf-8") as handle:
                json.dump({"tree": tree, "result": result.to_dict()}, handle)
        except OSError:
            pass
    return result


def explain(result: Classification) -> List[str]:
    """Plain lines describing the classification, for the terminal and the editor template."""
    lines = [f"Suggested: {result.header}",
             f"Why: {PREFIXES[result.prefix].lower()} ({result.confidence} confidence, from {'Claude' if result.source == 'claude' else 'rules'})"]
    for prefix, reason in result.secondary:
        lines.append(f"Also fits: {prefix} - {reason}")
    if result.split:
        lines.append("These look like separate changes; consider committing them separately:")
        for prefix, files in result.split:
            shown = ", ".join(files[:4]) + (f" and {len(files) - 4} more" if len(files) > 4 else "")
            lines.append(f"  {prefix}: {shown}")
    return lines


# ------------------------------------------------------------ commands

def cmd_suggest(args) -> int:
    result = suggestion(use_ai=not args.no_ai, cache=False)
    if result is None:
        say("Nothing is staged.")
        return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(result.header)
        if result.body:
            print()
            print(result.body)
        say()
        for line in explain(result)[1:]:
            say(f"{DIM}{line}{RESET}")
    return 0


def _tty_input(prompt: str) -> Optional[str]:
    """Read a line from the terminal even inside a git hook (where stdin is not the terminal)."""
    try:
        with open("/dev/tty", "r+") as tty:
            tty.write(prompt)
            tty.flush()
            return tty.readline().strip()
    except OSError:
        return None


def choose_prefix(current: str) -> str:
    names = list(PREFIXES)
    say()
    for index, name in enumerate(names, 1):
        say(f"  {index}. {name:<11} {PREFIXES[name]}{'  (current)' if name == current else ''}")
    answer = _tty_input("Prefix number: ")
    if answer and answer.isdigit() and 1 <= int(answer) <= len(names):
        return names[int(answer) - 1]
    return current


def cmd_commit(args) -> int:
    """Interactive review: accept, edit, change the prefix, or quit, then commit."""
    result = suggestion(use_ai=not args.no_ai)
    if result is None:
        say("Nothing is staged. Stage changes with git add first.")
        return 1
    header, body = result.header, result.body
    while True:
        say()
        say(f"{BOLD}{header}{RESET}")
        if body:
            say(f"{DIM}{body}{RESET}")
        for line in explain(result)[1:]:
            say(f"{YELLOW}{line}{RESET}")
        answer = (_tty_input("\n[a]ccept  [e]dit  [p]refix  [d]escription  [q]uit: ") or "q").lower()[:1]
        if answer == "a":
            return subprocess.call(["git", "commit", "-m", header] + (["-m", body] if body else []) + args.git_args)
        if answer == "e":
            return subprocess.call(["git", "commit", "-e", "-m", header] + (["-m", body] if body else []) + args.git_args)
        if answer == "p":
            header = f"{choose_prefix(header.split(':', 1)[0])}: {header.split(': ', 1)[1]}"
        elif answer == "d":
            text = _tty_input("Description: ")
            if text:
                header = f"{header.split(':', 1)[0]}: {strip_prefix(text)}"
        elif answer == "q":
            say("Not committed.")
            return 1
        problem = check(header)
        if problem:
            say(f"{YELLOW}Note: {problem}{RESET}")


def cmd_check_msg(args) -> int:
    with open(args.file, encoding="utf-8") as handle:
        message = handle.read()
    problem = check(message)
    if problem is None:
        return 0
    say(f"whackiest: commit message rejected: {problem}.")
    result = suggestion(use_ai=False)
    if result:
        say(f"whackiest: suggested: {result.header}")
    say("whackiest: format is '<prefix>: <description>' with a prefix from: " + ", ".join(PREFIXES))
    say("whackiest: to skip this check once: git commit --no-verify (or WHACKIEST_SKIP=1)")
    return 1


def hook_pre_commit() -> int:
    """Analyse the staged change before the commit is created. Never blocks the commit."""
    try:
        result = suggestion()
    except Exception as error:  # a classifier problem must never stop someone committing
        say(f"whackiest: couldn't analyse the staged changes ({error})")
        return 0
    if result:
        say(f"whackiest: {result.header}{'  (mixed change: see the suggestion in your editor)' if result.ambiguous else ''}")
    return 0


def hook_prepare(message_file: str, source: str = "") -> int:
    """Put the suggestion into the commit message, or prefix a message given with -m."""
    source = source or os.environ.get("PRE_COMMIT_COMMIT_MSG_SOURCE", "")
    if source in ("merge", "squash", "commit"):
        return 0
    try:
        result = suggestion()
    except Exception as error:
        say(f"whackiest: couldn't analyse the staged changes ({error})")
        return 0
    if result is None:
        return 0
    with open(message_file, encoding="utf-8") as handle:
        current = handle.read()
    given = first_line(current)

    if source == "message" or (given and not source):
        if check(current) is None:
            return 0
        keep = strip_prefix(given)
        answer = None
        if not os.environ.get("CI"):
            say(f"\nwhackiest: your message:  {given}\nwhackiest: suggested:     {result.header}")
            answer = _tty_input("whackiest: use [s]uggested, [p]refix yours with '" + result.prefix + ":', or [k]eep? ")
        answer = (answer or "p").lower()[:1]
        if answer == "k":
            return 0
        header = result.header if answer == "s" else f"{result.prefix}: {keep[0].lower() + keep[1:] if keep else result.description}"
        if len(header) > SUBJECT_MAX:
            header = header[: SUBJECT_MAX - 1].rsplit(" ", 1)[0] + "…"
        rest = current.split(given, 1)[1] if given in current else ""
        new = header + rest
        if answer == "s" and result.body and not rest.strip():
            new = header + "\n\n" + result.body + "\n"
        with open(message_file, "w", encoding="utf-8") as handle:
            handle.write(new)
        say(f"whackiest: using: {header}")
        return 0

    comments = ["", "# ---- wHACKiest ----"] + [f"# {line}" for line in explain(result)] + [
        "# Edit the message above if it's wrong. Prefixes: " + ", ".join(PREFIXES),
        "# Save to commit; leave the message empty to abort."]
    with open(message_file, "w", encoding="utf-8") as handle:
        handle.write(result.header + "\n\n" + (result.body + "\n" if result.body else "") + "\n".join(comments) + "\n" + current)
    return 0


def cmd_hook(args) -> int:
    if os.environ.get("WHACKIEST_SKIP"):
        return 0
    if args.name == "pre-commit":
        return hook_pre_commit()
    if args.name == "prepare-commit-msg":
        return hook_prepare(args.args[0], args.args[1] if len(args.args) > 1 else "")
    if args.name == "commit-msg":
        args.file = args.args[0]
        return cmd_check_msg(args)
    say(f"whackiest: unknown hook {args.name}")
    return 0


# ------------------------------------------------------------ install

HOOK_SCRIPT = """#!/bin/sh
# wHACKiest {name} hook. Installed by: whackiest install. Remove this file to uninstall.
[ -n "$WHACKIEST_SKIP" ] && exit 0
here="$(dirname "$0")"
if [ -x "$here/{name}.pre-whackiest" ]; then "$here/{name}.pre-whackiest" "$@" || exit $?; fi
top="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
tool="$top/tools/whackiest/whackiest.py"
[ -f "$tool" ] || tool="{fallback}"
[ -f "$tool" ] || exit 0
# The interpreter that installed the hook first; then a real python3/python (on Windows the
# WindowsApps entries are Microsoft Store stubs that run nothing); then the Windows py launcher.
py="{python}"
[ -x "$py" ] || py=""
if [ -z "$py" ]; then
  for candidate in python3 python; do
    found="$(command -v "$candidate" 2>/dev/null)" || continue
    case "$found" in *WindowsApps*) continue ;; esac
    py="$found"; break
  done
fi
if [ -z "$py" ] && command -v py >/dev/null 2>&1; then exec py -3 "$tool" hook {name} "$@"; fi
[ -n "$py" ] || exit 0
exec "$py" "$tool" hook {name} "$@"
"""


def cmd_install(args) -> int:
    target = os.path.abspath(args.path or ".")
    try:
        top = root(target)
    except GitError:
        say(f"{target} is not a git repository")
        return 1
    if args.copy:
        destination = os.path.join(top, "tools", "whackiest")
        if os.path.abspath(destination) != TOOL_DIR:
            shutil.copytree(TOOL_DIR, destination, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
            say(f"Copied the tool to {os.path.relpath(destination, top)}/")
        workflow = os.path.join(top, ".github", "workflows", "whackiest-readme.yml")
        if not os.path.exists(workflow):
            os.makedirs(os.path.dirname(workflow), exist_ok=True)
            shutil.copy(os.path.join(TOOL_DIR, "workflow-template.yml"), workflow)
            say("Added .github/workflows/whackiest-readme.yml")
    hooks_dir = git_path("hooks", cwd=top)
    os.makedirs(hooks_dir, exist_ok=True)
    fallback = os.path.join(TOOL_DIR, "whackiest.py")
    for name in ("pre-commit", "prepare-commit-msg", "commit-msg"):
        path = os.path.join(hooks_dir, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as handle:
                ours = "wHACKiest" in handle.read()
            # Renamed only after the file is closed: Windows refuses to move a file that is still open.
            if not ours:
                os.replace(path, path + ".pre-whackiest")
                say(f"Kept your existing {name} hook; it still runs first ({name}.pre-whackiest)")
        # Shell scripts want forward slashes, also on Windows.
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(HOOK_SCRIPT.format(name=name, fallback=fallback.replace("\\", "/"),
                                            python=sys.executable.replace("\\", "/")))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    say(f"Installed pre-commit, prepare-commit-msg and commit-msg hooks in {os.path.relpath(hooks_dir, top)}")
    say("Claude suggestions: " + ("on" if ai.enabled() else "off (set ANTHROPIC_API_KEY and pip install anthropic to turn on)"))
    return 0


# ------------------------------------------------------------ readme

def cmd_readme(args) -> int:
    from .readme import facts_text, generate
    top = root(args.path or ".")
    text, facts, source = generate(top, use_ai=not args.no_ai, force=args.force)
    if args.profile:
        print(facts_text(facts))
        return 0
    path = os.path.join(top, "README.md")
    current = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    changed = text != current
    if args.check:
        say("README is up to date." if not changed else "README is out of date; run: whackiest readme --write")
        return 1 if changed else 0
    if args.write:
        if changed:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        say(f"README {'updated' if changed else 'already up to date'} (project type: {facts.category}, written by {source}).")
        return 0
    print(text)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="whackiest", description="wHACKiest commit classification and README generation")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("suggest", help="print the suggested commit message for what is staged")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-ai", action="store_true")
    p.set_defaults(func=cmd_suggest)
    p = sub.add_parser("commit", help="review, edit and approve the suggestion, then commit")
    p.add_argument("--no-ai", action="store_true")
    p.add_argument("git_args", nargs=argparse.REMAINDER, help="extra arguments passed to git commit")
    p.set_defaults(func=cmd_commit)
    p = sub.add_parser("check-msg", help="check a commit message file against the convention")
    p.add_argument("file")
    p.set_defaults(func=cmd_check_msg)
    p = sub.add_parser("hook", help="entry point for git hooks")
    p.add_argument("name")
    p.add_argument("args", nargs="*")
    p.set_defaults(func=cmd_hook)
    p = sub.add_parser("install", help="install the git hooks (and with --copy, the tool and README workflow)")
    p.add_argument("--path", help="repository to install into (default: current)")
    p.add_argument("--copy", action="store_true", help="also copy the tool and the README workflow into that repository")
    p.set_defaults(func=cmd_install)
    p = sub.add_parser("readme", help="generate the project-specific README section")
    p.add_argument("--path")
    p.add_argument("--write", action="store_true", help="write README.md")
    p.add_argument("--check", action="store_true", help="exit 1 if README.md is out of date")
    p.add_argument("--force", action="store_true", help="regenerate even if the repository hasn't changed")
    p.add_argument("--profile", action="store_true", help="print the facts gathered about the repository")
    p.add_argument("--no-ai", action="store_true")
    p.set_defaults(func=cmd_readme)
    args = parser.parse_args(argv)
    return args.func(args)
