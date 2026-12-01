# Contributing

Read [`ONBOARDING.md`](ONBOARDING.md) for setup and who owns what, and [`AGENTS.md`](AGENTS.md) if you work with a coding agent. This page covers commits.

## Commit messages: the wHACKiest convention

Every commit message is `<prefix>: <description>`, at most 72 characters:

| Prefix | For | Prefix | For |
| --- | --- | --- | --- |
| `whack` | new features | `blueprint` | architecture, refactoring, CI, config |
| `unbreak` | bug fixes | `scribble` | documentation |
| `polish` | UI/UX | `tune` | performance |
| `brainwave` | AI/ML | `checkpoint` | tests and validation |
| `experiment` | prototypes | | |

Merge, revert and `fixup!` commits are exempt.

## Install the hooks once per clone

Python 3.8 or newer is enough; nothing to `pip install`.

```bash
python3 tools/whackiest/whackiest.py install        # macOS / Linux
py tools\whackiest\whackiest.py install              # Windows
```

This writes `pre-commit`, `prepare-commit-msg` and `commit-msg` into `.git/hooks` (or `core.hooksPath`). A hook you already had is kept and still runs first. Git worktrees share the main clone's hooks, so install once in the main clone. To uninstall, delete those three files.

What they do:

- `git commit` opens your editor with a suggested message built from the staged diff, with the reasoning in `#` comments (confidence, other categories that fit, files that look like a separate commit). Edit it or save it as is.
- `git commit -m "fix login"` asks whether to use the suggestion or prefix your message (`unbreak: fix login`). Without a terminal (IDEs, scripts) your message gets the classified prefix.
- `git commit -m "feat: x"`: a prefix outside the convention is replaced by the classified one (checked: it became `scribble: x` for a docs change). A message that still doesn't follow the convention when you save it, for example after editing it in the editor, is rejected by `commit-msg` with a suggestion. Skip the hooks once with `--no-verify` or `WHACKIEST_SKIP=1`.

The suggestion is a starting point, not a verdict. The rules read file paths and added lines, so the description often names files ("add scripts") rather than intent, and mixed commits get the larger category. Rewrite the description when it doesn't say what changed and why. `python3 tools/whackiest/whackiest.py suggest` shows the suggestion without committing.

With the [pre-commit framework](https://pre-commit.com) instead: see [`tools/whackiest/README.md`](tools/whackiest/README.md).

## The README's generated section

The block between `<!-- whackiest:begin -->` and `<!-- whackiest:end -->` in `README.md` is generated; edit outside it. After merging to `master`, `.github/workflows/whackiest-readme.yml` regenerates it and proposes the change as a `scribble: refresh README` pull request from the `whackiest/readme` branch. Check locally with:

```bash
python3 tools/whackiest/whackiest.py readme --check --no-ai
```

## Turning on Claude for messages and the README

Nothing uses a language model until a key exists. This tool is the only place in the repository that does, and it never takes part in Privora's decisions. Once a key exists, do the following.

**On your machine (commit messages):**

```bash
python3 -m pip install "anthropic>=0.70"
export ANTHROPIC_API_KEY=...            # keep it out of the repository and out of .env.* files you share
python3 tools/whackiest/whackiest.py suggest          # "from claude" in the Why: line means Claude wrote it
```

`WHACKIEST_AI=0` turns Claude off again; `WHACKIEST_MODEL` and `WHACKIEST_TIMEOUT` change the model (default `claude-opus-5-5`) and the time limit. If the call fails, times out or is declined, the rules write the message, so commits never block on the network.

**On GitHub (README Action), a repository admin:**

1. *Settings → Secrets and variables → Actions → New repository secret*: `ANTHROPIC_API_KEY`.
2. *Settings → Actions → General → Workflow permissions*: tick *Allow GitHub Actions to create and approve pull requests* (otherwise the run pushes the branch and prints a compare link).
3. *Actions → README (wHACKiest) → Run workflow* on `master`. With the secret present the Action installs `anthropic` and the generated block's marker says `source=claude`; review the pull request's sections against the code before merging.
4. Pull requests opened by `github-actions[bot]` don't trigger CI on their own; a maintainer approves or re-runs the checks.

**Recording the result:** add the five `suggest` outputs and the README pull request link to `docs/VERIFICATION.md` (backlog item B1), with anything Claude got wrong.
