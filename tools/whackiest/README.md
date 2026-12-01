# wHACKiest tooling

Our entry for **wHACKiest Brownie Challenge 1**: commit classification with git hooks, and a README that keeps itself specific to the project with a GitHub Action. It works in any git repository, not only Privora.

- **Commit classification.** Before each commit the hooks read the staged diff, pick a wHACKiest prefix, write a message from what actually changed, and put it in your editor to review, edit and approve. A `-m` message without a prefix gets one. Mixed changes are reported with their other categories and a suggested split.
- **README generation.** The Action reads the repository and its problem statement, works out what kind of project it is (AI/ML, fintech, web app, developer tool, security, other), and keeps a generated section of `README.md` with the sections that kind of project needs. Text outside that section is never touched, and sections a person already wrote are not repeated.

With an `ANTHROPIC_API_KEY` (and `pip install anthropic`), Claude (`claude-opus-5-5`, structured JSON output) writes the messages and README sections. Without one, or if the call fails or is declined, deterministic rules do it, so nothing depends on the network. Claude's answers are checked: an unknown prefix or an empty description falls back to the rules.

## The convention

| Prefix | Purpose |
| --- | --- |
| `whack` | New features |
| `unbreak` | Bug fixes |
| `polish` | UI/UX improvements |
| `brainwave` | AI/ML implementations |
| `experiment` | Experiments and prototypes |
| `blueprint` | Architecture and refactoring |
| `scribble` | Documentation |
| `tune` | Performance improvements |
| `checkpoint` | Testing and validation |

Format: `<prefix>: <description>`, at most 72 characters, for example `unbreak: resolve API timeout issue`. Merge, revert and `fixup!` commits are exempt.

## Installation

Python 3.8 or newer and git. No packages are required; `anthropic` is optional.

```bash
python3 tools/whackiest/whackiest.py install                 # hooks for this repository
python3 tools/whackiest/whackiest.py install --path ../other-repo --copy   # copy the tool + README workflow into another repo and install there
pip install anthropic && export ANTHROPIC_API_KEY=...        # optional: Claude-written messages
```

`install` writes `pre-commit`, `prepare-commit-msg` and `commit-msg` hooks (into `core.hooksPath` if set). An existing hook is kept and still runs first. Remove the files to uninstall.

With the [pre-commit framework](https://pre-commit.com) instead:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/binarybranch30/Privora
    rev: master
    hooks:
      - id: whackiest-suggest
      - id: whackiest-check
```

```bash
pre-commit install --hook-type prepare-commit-msg --hook-type commit-msg
```

## Commands

| Command | What it does |
| --- | --- |
| `whackiest.py suggest [--json] [--no-ai]` | Print the suggested message for what is staged, with the reasoning. |
| `whackiest.py commit [--no-ai] [-- git args]` | Review the suggestion: **a**ccept, **e**dit in your editor, change the **p**refix or **d**escription, or **q**uit; then commit. |
| `whackiest.py check-msg FILE` | Check a message file against the convention (what the `commit-msg` hook runs). |
| `whackiest.py install [--path REPO] [--copy]` | Install the hooks; `--copy` also adds the tool and the README workflow to another repository. |
| `whackiest.py readme [--write] [--check] [--force] [--profile] [--no-ai]` | Print, write or check the generated README section; `--profile` prints the facts it found. |

What happens at commit time:

| You run | The hooks |
| --- | --- |
| `git commit` | `pre-commit` analyses the staged change once (cached by the staged tree). `prepare-commit-msg` opens your editor with the suggested message and an explanation in `#` comments: confidence, other categories that fit, files that look like a separate commit. Save to commit, or edit it first. |
| `git commit -m "fix login"` | In a terminal you're asked: use the suggestion, prefix your message (`unbreak: fix login`), or keep it. Without a terminal (IDEs, CI) your message gets the classified prefix. |
| `git commit -m "feat: x"` | `commit-msg` rejects messages that don't follow the convention and prints a suggestion. Skip once with `--no-verify` or `WHACKIEST_SKIP=1`. |

Settings: `WHACKIEST_AI=0` turns Claude off; `WHACKIEST_MODEL` picks another model; `WHACKIEST_TIMEOUT` (seconds) bounds the call.

## How classification works

The rules score each staged file by its path (tests → `checkpoint`, Markdown → `scribble`, `experiments/` → `experiment`, model files and ML folders → `brainwave`, styles and components → `polish`, config, CI and migrations → `blueprint`) and by the lines it adds (new functions and routes → `whack`, guards and error handling replacing lines → `unbreak`, caching and batching → `tune`, ML imports → `brainwave`, class names and styling → `polish`, comment-only edits → `scribble`). Scores are weighted by size and summed. The top category is the prefix; runners-up within half its score are reported as secondary, and file groups that each hold a quarter of the change are suggested as separate commits. The description names what was added or changed (new function names, the files touched).

## README generation

`readme` gathers facts from the repository: languages, dependencies from `package.json`, `pyproject.toml`, `requirements*.txt`, `go.mod` and `Cargo.toml`, install, run and test commands, top-level folders, docs, and the problem statement (`PROBLEM_STATEMENT.md`, `BRIEF.md`, `PRODUCT.md` or the files named in `.whackiest.json`).

It also reads what the product's code says it does. Python is parsed (with `ast`), not pattern-matched:

- each module's docstring says what the module is for, and these become a components table;
- route handlers are grouped by the app that serves them and by API area (`/api/orders`), and an area is described by the module of the same name (`orders.py`);
- MCP tools are grouped by the server they belong to (`FastMCP("...")`), each with its `title` or docstring, so agent-facing tools aren't mixed up with internal ones;
- argparse subcommands come with their help text and how to run them (`python -m package.module command`).

Tooling, tests, scripts, migrations, docs and fixture data are not the product, so they never show up as features. Add more with `exclude` in `.whackiest.json`, or force paths back in with `include`.

It scores the project type from those facts and the problem statement's wording, and uses that type's section plan:

| Type | Sections |
| --- | --- |
| AI/ML | Overview, Models, Datasets, Evaluation metrics, Training and inference, Getting started |
| Fintech | Financial use case, Transaction workflows, Security considerations, Compliance and data handling |
| Web app | Features, Architecture, Installation, Usage, API, Tech stack |
| Developer tool | Installation, Commands, Integrations, Configuration, How it works |
| Security | Threat model, How enforcement works, Security boundaries, Audit and evidence, Features |

Doc-backed sections (threat model, audit and evidence, compliance) summarise the matching document: each of its sections with the first sentence written under it.

Planned sections the README already covers (an "Installation" or "Quick start" heading, a "Security model" section) are skipped. Rules mode writes a section only from material it found, such as the actual endpoints or the headings of `docs/SECURITY_MODEL.md`, and leaves out sections it has nothing real for. The generated section sits between `<!-- whackiest:begin -->` and `<!-- whackiest:end -->` with a fingerprint of the facts, so an unchanged repository isn't rewritten.

`.whackiest.json` (optional):

```json
{ "name": "Privora", "problem_statement": ["PRODUCT.md"], "exclude": ["workspaces/"], "category": "security" }
```

## Integrations

- **GitHub Action** (`tools/whackiest/action.yml`): composite action. In this repository `.github/workflows/whackiest-readme.yml` runs it on every push to `master` except README-only pushes, and opens or updates a `scribble: refresh README` pull request from the `whackiest/readme` branch. Add an `ANTHROPIC_API_KEY` repository secret for Claude-written sections. For the pull request to be opened automatically, an admin enables *Settings → Actions → General → Allow GitHub Actions to create and approve pull requests*; otherwise the branch is pushed and the run prints a compare link.

  ```yaml
  - uses: binarybranch30/Privora/tools/whackiest@master
    with:
      anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
      mode: pr        # or: commit, check
  ```

- **Git hooks** and the **pre-commit framework**, as above.

## Tests

```bash
pytest -q tools/whackiest/tests
```

They build real git repositories in temporary folders. They cover each category, mixed and ambiguous changes, the hooks end to end (prefixing, rejecting, keeping an existing hook), Claude answers being validated, and README plans for each project type, including preserving hand-written sections and not rewriting an unchanged repository.
