"""Tests for the wHACKiest tool: real git repositories in temporary folders, no network."""
import json
import os
import subprocess
import sys

import pytest

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, TOOL)

from whackiest import ai, readme  # noqa: E402
from whackiest.classify import classify  # noqa: E402
from whackiest.conventions import check  # noqa: E402
from whackiest.gitio import parse_patch, staged_changes  # noqa: E402

SCRIPT = os.path.join(TOOL, "whackiest.py")


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.setenv("WHACKIEST_AI", "0")
    monkeypatch.setenv("CI", "1")  # hooks never prompt on a terminal during tests
    for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(key, raising=False)


def run(cwd, *args, check=True):
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "T",
           "GIT_COMMITTER_EMAIL": "t@example.org"}
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env)
    if check and result.returncode:
        raise AssertionError(result.stderr + result.stdout)
    return result


@pytest.fixture
def repo(tmp_path):
    run(tmp_path, "git", "init", "-q", "-b", "main")
    (tmp_path / "app.py").write_text("def handler(user):\n    return user.name\n")
    (tmp_path / "README.md").write_text("# Demo\n\nA demo app.\n")
    run(tmp_path, "git", "add", ".")
    run(tmp_path, "git", "commit", "-qm", "whack: start")
    return tmp_path


def write(root, path, text):
    full = root / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)


def staged(repo):
    run(repo, "git", "add", "-A")
    return classify(staged_changes(cwd=str(repo)))


# ---------------------------------------------------------------- convention

@pytest.mark.parametrize("message,ok", [
    ("whack: add google login", True), ("unbreak: resolve API timeout issue", True), ("scribble: update guide\n\nbody", True),
    ("feat: add login", False), ("add login", False), ("Merge branch 'x'", True), ("polish: " + "x" * 80, False), ("", False),
])
def test_convention(message, ok):
    assert (check(message) is None) is ok


# ---------------------------------------------------------------- classification

def test_documentation_only_is_scribble(repo):
    write(repo, "docs/install.md", "# Install\n\nRun it.\n")
    result = staged(repo)
    assert result.prefix == "scribble" and result.description.startswith("add")


def test_tests_only_is_checkpoint(repo):
    write(repo, "tests/test_handler.py", "from app import handler\n\ndef test_handler():\n    assert handler\n")
    assert staged(repo).prefix == "checkpoint"


def test_new_module_is_a_feature_named_after_what_it_adds(repo):
    write(repo, "billing.py", "def create_invoice(order):\n    return {'total': order.total}\n\n\nclass InvoiceStore:\n    pass\n")
    result = staged(repo)
    assert result.prefix == "whack"
    assert "create invoice" in result.description


def test_small_guarded_edit_is_a_fix(repo):
    write(repo, "app.py", "def handler(user):\n    if user is None:\n        return ''\n    return user.name\n")
    result = staged(repo)
    assert result.prefix == "unbreak" and result.description.startswith("fix")


def test_styles_are_polish(repo):
    write(repo, "web/styles/site.css", "body { margin: 0; font-family: sans-serif; }\n.button:hover { color: red; }\n")
    assert staged(repo).prefix == "polish"


def test_model_code_is_brainwave(repo):
    write(repo, "predict.py", "import torch\n\nmodel = torch.nn.Linear(4, 1)\n\ndef predict(x):\n    return model(x)\n")
    assert staged(repo).prefix == "brainwave"


def test_caching_is_tune(repo):
    write(repo, "app.py", "from functools import lru_cache\n\n@lru_cache(maxsize=1024)\ndef handler(user):\n    return user.name\n")
    assert staged(repo).prefix == "tune"


def test_pure_rename_is_blueprint(repo):
    run(repo, "git", "mv", "app.py", "handlers.py")
    result = staged(repo)
    assert result.prefix == "blueprint" and result.description.startswith("move")


def test_experiment_folder(repo):
    write(repo, "experiments/try_rerank.py", "def rerank(items):\n    return sorted(items)\n")
    assert staged(repo).prefix == "experiment"


def test_mixed_change_reports_secondary_and_split(repo):
    write(repo, "billing.py", "\n".join(f"def step_{i}(x):\n    return x + {i}\n" for i in range(12)))
    write(repo, "docs/billing.md", "# Billing\n\n" + "\n".join(f"Step {i} adds {i}." for i in range(30)) + "\n")
    result = staged(repo)
    assert result.prefix in ("whack", "scribble")
    assert result.secondary, "the other category should be reported"
    assert {p for p, _ in result.split} == {"whack", "scribble"}
    assert result.confidence in ("medium", "low")


def test_new_files_are_not_bug_fixes_and_batches_are_named_by_folder(repo):
    for name in ("engine.py", "rules.py", "store.py"):
        write(repo, f"payments/{name}", "def handle(x):\n    if x is None:\n        return None\n    try:\n        return x\n"
                                         "    except ValueError:\n        raise\n")
    result = staged(repo)
    assert result.prefix == "whack" and result.description == "add payments"


def test_a_source_file_named_readme_is_not_documentation(repo):
    write(repo, "readme_builder.py", "def build(text):\n    return text\n")
    assert staged(repo).prefix == "whack"


def test_nothing_staged(repo):
    assert classify(staged_changes(cwd=str(repo))) is None


def test_parse_patch_handles_new_deleted_and_binary():
    patch = ("diff --git a/x.py b/x.py\nnew file mode 100644\n--- /dev/null\n+++ b/x.py\n@@ -0,0 +1 @@\n+print(1)\n"
             "diff --git a/old.txt b/old.txt\ndeleted file mode 100644\n--- a/old.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n"
             "diff --git a/logo.png b/logo.png\nBinary files a/logo.png and b/logo.png differ\n")
    changes = parse_patch(patch)
    assert [(c.path, c.status, c.binary) for c in changes] == [("x.py", "A", False), ("old.txt", "D", False), ("logo.png", "M", True)]
    assert changes[0].added == ["print(1)"]


def test_claude_answer_is_used_and_validated(repo, monkeypatch):
    from whackiest import cli
    monkeypatch.setattr(ai, "enabled", lambda: True)
    monkeypatch.setattr(ai, "_call", lambda *a, **k: {"prefix": "unbreak", "description": "Resolve empty user names.",
                                                       "body": "Guard against missing users.", "confidence": "high",
                                                       "secondary": [], "split": []})
    write(repo, "app.py", "def handler(user):\n    return user.name or ''\n")
    run(repo, "git", "add", "-A")
    monkeypatch.chdir(repo)
    result = cli.suggestion(cache=False)
    assert result.header == "unbreak: resolve empty user names" and result.source == "claude"


def test_bad_claude_answer_falls_back_to_rules(repo, monkeypatch):
    from whackiest import cli
    monkeypatch.setattr(ai, "enabled", lambda: True)
    monkeypatch.setattr(ai, "_call", lambda *a, **k: {"prefix": "feat", "description": "x"})
    write(repo, "docs/a.md", "# A\n")
    run(repo, "git", "add", "-A")
    monkeypatch.chdir(repo)
    assert cli.suggestion(cache=False).source == "rules"


# ---------------------------------------------------------------- hooks, end to end

def last_subject(repo):
    return run(repo, "git", "log", "-1", "--format=%s").stdout.strip()


def test_installed_hooks_prefix_and_enforce(repo):
    run(repo, sys.executable, SCRIPT, "install")
    for name in ("pre-commit", "prepare-commit-msg", "commit-msg"):
        assert os.access(repo / ".git" / "hooks" / name, os.X_OK)

    write(repo, "docs/usage.md", "# Usage\n\nRun the app.\n")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-qm", "Document usage")          # no prefix: the hook adds the classified one
    assert last_subject(repo) == "scribble: document usage"

    write(repo, "app.py", "def handler(user):\n    if user is None:\n        return ''\n    return user.name\n")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-qm", "polish: handle missing user")  # already conventional: kept as written
    assert last_subject(repo) == "polish: handle missing user"

    write(repo, "app.py", "def handler(user):\n    return ''\n")
    run(repo, "git", "add", "-A")
    rejected = run(repo, "git", "commit", "-qm", "feat: nope", "--no-verify", check=False)  # bypass works
    assert rejected.returncode == 0


def test_commit_msg_hook_rejects_a_bad_message(repo):
    run(repo, sys.executable, SCRIPT, "install")
    message = repo / "msg.txt"
    message.write_text("update stuff\n")
    result = run(repo, sys.executable, SCRIPT, "hook", "commit-msg", str(message), check=False)
    assert result.returncode == 1 and "rejected" in result.stderr


def test_editor_commit_gets_the_suggestion_with_explanation(repo):
    write(repo, "tests/test_more.py", "def test_more():\n    assert True\n")
    run(repo, "git", "add", "-A")
    message = repo / ".git" / "COMMIT_EDITMSG"
    message.write_text("\n# Please enter the commit message for your changes.\n")
    run(repo, sys.executable, SCRIPT, "hook", "prepare-commit-msg", str(message))
    text = message.read_text()
    assert text.startswith("checkpoint: add tests for more")
    assert "# ---- wHACKiest ----" in text and "# Please enter the commit message" in text


def test_existing_hook_is_kept_and_chained(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho mine >> \"$(git rev-parse --git-dir)/ran\"\n")
    hook.chmod(0o755)
    run(repo, sys.executable, SCRIPT, "install")
    write(repo, "docs/x.md", "# X\n")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-qm", "scribble: add x")
    assert (repo / ".git" / "ran").read_text().strip() == "mine"


# ---------------------------------------------------------------- README

def make(tmp_path, files):
    tmp_path.mkdir(parents=True, exist_ok=True)
    run(tmp_path, "git", "init", "-q", "-b", "main")
    for path, text in files.items():
        write(tmp_path, path, text)
    run(tmp_path, "git", "add", "-A")
    return str(tmp_path)


def test_web_app_readme_has_web_sections(tmp_path):
    root = make(tmp_path, {
        "package.json": json.dumps({"name": "shop", "description": "A storefront dashboard for small shops.",
                                    "dependencies": {"next": "16", "react": "19"}, "scripts": {"dev": "next dev"}}),
        "package-lock.json": "{}", "app/page.tsx": "export default function Page() { return null }",
        "app/orders/page.tsx": "export default function Orders() { return null }",
        "api/server.py": "@app.get('/api/orders')\ndef orders():\n    return []\n",
    })
    text, facts, source = readme.generate(root, use_ai=False)
    assert facts.category == "web-app" and source == "rules"
    assert "## Features" in text and "`/orders`" in text and "## Installation" in text and "npm ci" in text
    assert text.startswith("# ") and readme.BEGIN in text


def test_ai_ml_and_fintech_and_dev_tool_get_their_own_structure(tmp_path):
    ml = make(tmp_path / "ml", {"requirements.txt": "torch\nscikit-learn\n", "notebooks/explore.ipynb": "{}",
                                "models/clf.pkl": "x", "data/train/a.csv": "1"})
    text, facts, _ = readme.generate(ml, use_ai=False)
    assert facts.category == "ai-ml" and "## Models" in text and "## Datasets" in text

    fin = make(tmp_path / "fin", {"requirements.txt": "stripe\nfastapi\n", "PROBLEM_STATEMENT.md":
                                  "Reconcile UPI payments and bank transactions for small merchants. Every transaction is matched to a ledger entry.\n"})
    text, facts, _ = readme.generate(fin, use_ai=False)
    assert facts.category == "fintech" and facts.problem_source == "PROBLEM_STATEMENT.md"
    assert "## Financial use case" in text and "Reconcile UPI payments" in text

    tool = make(tmp_path / "tool", {"pyproject.toml": "[project]\nname='lintx'\ndescription = \"A linter CLI.\"\n"
                                    "dependencies = [\n  \"click\",\n]\n[project.scripts]\nlintx = 'lintx:main'\n",
                                    "lintx.py": "sub.add_parser('scan')\nsub.add_parser('fix')\n"})
    text, facts, _ = readme.generate(tool, use_ai=False)
    assert facts.category == "dev-tool" and "## Commands" in text and "`scan`" in text


def test_existing_docs_are_preserved_and_not_duplicated(tmp_path):
    original = "# Shop\n\nHand-written intro.\n\n## Installation\n\nAsk Priya.\n"
    root = make(tmp_path, {"README.md": original, "package.json": json.dumps({"dependencies": {"next": "16", "react": "19"}}),
                           "app/page.tsx": "x"})
    text, _, _ = readme.generate(root, use_ai=False)
    assert text.startswith(original.rstrip())
    generated = text.split(readme.BEGIN, 1)[1]
    assert "## Installation" not in generated, "a section the author wrote isn't generated again"


def test_regeneration_replaces_only_the_block_and_is_stable(tmp_path):
    root = make(tmp_path, {"README.md": "# Shop\n\nIntro.\n", "package.json": json.dumps({"dependencies": {"next": "16"}}),
                           "app/page.tsx": "x"})
    first, _, _ = readme.generate(root, use_ai=False)
    (tmp_path / "README.md").write_text(first)
    _, _, source = readme.generate(root, use_ai=False)
    assert source == "unchanged", "nothing in the repository changed, so nothing is rewritten"
    (tmp_path / "README.md").write_text(first.replace("Intro.", "Intro, edited by hand."))
    write(tmp_path, "app/cart/page.tsx", "x")
    run(tmp_path, "git", "add", "-A")
    third, _, source = readme.generate(root, use_ai=False)
    assert source == "rules" and "Intro, edited by hand." in third and "`/cart`" in third
    assert third.count(readme.BEGIN) == 1
