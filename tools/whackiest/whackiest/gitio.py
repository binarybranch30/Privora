"""Small, dependency-free wrappers around the git command line."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional


class GitError(RuntimeError):
    pass


def git(*args: str, cwd: Optional[str] = None, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def root(cwd: Optional[str] = None) -> str:
    return git("rev-parse", "--show-toplevel", cwd=cwd).strip()


def git_path(name: str, cwd: Optional[str] = None) -> str:
    """A path inside .git that also works in worktrees and with core.hooksPath."""
    path = git("rev-parse", "--git-path", name, cwd=cwd).strip()
    return path if os.path.isabs(path) else os.path.join(cwd or os.getcwd(), path)


def staged_tree(cwd: Optional[str] = None) -> str:
    """A hash of exactly what is staged, used to reuse one analysis across hooks."""
    return git("write-tree", cwd=cwd).strip()


@dataclass
class FileChange:
    path: str
    status: str = "M"  # A added, M modified, D deleted, R renamed
    old_path: Optional[str] = None
    binary: bool = False
    added: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.added) + len(self.removed)


def staged_changes(cwd: Optional[str] = None) -> List[FileChange]:
    return parse_patch(git("diff", "--cached", "-M", "--unified=0", "--no-color", "--no-ext-diff", cwd=cwd))


def staged_patch(cwd: Optional[str] = None, context: int = 2) -> str:
    return git("diff", "--cached", "-M", f"--unified={context}", "--no-color", "--no-ext-diff", cwd=cwd)


def parse_patch(patch: str) -> List[FileChange]:
    changes: List[FileChange] = []
    current: Optional[FileChange] = None
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            parts = line.split(" b/", 1)
            current = FileChange(path=parts[1] if len(parts) == 2 else line.split()[-1])
            changes.append(current)
        elif current is None:
            continue
        elif line.startswith("new file mode"):
            current.status = "A"
        elif line.startswith("deleted file mode"):
            current.status = "D"
        elif line.startswith("rename from "):
            current.status, current.old_path = "R", line[len("rename from "):]
        elif line.startswith("rename to "):
            current.path = line[len("rename to "):]
        elif line.startswith("Binary files "):
            current.binary = True
        elif line.startswith("+++") or line.startswith("---"):
            continue
        elif line.startswith("+"):
            current.added.append(line[1:])
        elif line.startswith("-"):
            current.removed.append(line[1:])
    return changes


def tracked_files(cwd: Optional[str] = None) -> List[str]:
    try:
        return [line for line in git("ls-files", cwd=cwd).splitlines() if line]
    except GitError:
        files = []
        for base, dirs, names in os.walk(cwd or "."):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "venv", ".venv", "dist", "build")]
            files.extend(os.path.relpath(os.path.join(base, n), cwd or ".") for n in names)
        return files
