"""Write a copy of a workspace registry whose loopback Policy Sandbox addresses use another port.

    python -m scripts.local_registry workspaces/sandbox.toml secrets/sandbox.local.toml --policy-port 3140

The launchers use this only when the local Policy Sandbox site runs on a port other than 8450, so a second
copy of the stack (or a test run) can live next to the usual one. Only `fixture = true` addresses of the form
https://127.0.0.1:<port>/p/<slug>/privacy change, and relative vault roots become absolute so the copy can
live in another folder. The copy is checked by loading it, and must describe the same workspace.
"""
import argparse
import re
import sys
from pathlib import Path

from privora.registry import load_registry

FIXTURE_LINE = re.compile(r'^(\s*policy_url\s*=\s*")https://127\.0\.0\.1(?::\d+)?(/p/[a-z0-9-]{1,40}/privacy")', re.M)
ROOT_LINE = re.compile(r'^(\s*root\s*=\s*")([^"\\]+)(")', re.M)


def toml_string(value):
    return value.replace("\\", "\\\\").replace('"', '\\"')


def rewrite(text, base, policy_port):
    if not 1 <= policy_port <= 65535:
        raise ValueError("The policy port must be between 1 and 65535")
    text = FIXTURE_LINE.sub(lambda m: f"{m.group(1)}https://127.0.0.1:{policy_port}{m.group(2)}", text)

    def absolute(match):
        root = Path(match.group(2))
        if root.is_absolute():
            return match.group(0)
        return f"{match.group(1)}{toml_string(str((base / root).resolve()))}{match.group(3)}"

    return ROOT_LINE.sub(absolute, text)


def write_local_registry(source, target, policy_port):
    source, target = Path(source).resolve(), Path(target).resolve()
    original = load_registry(source)
    text = rewrite(source.read_text(encoding="utf-8"), source.parent, policy_port)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    copy = load_registry(temporary)
    if (copy.workspace.id != original.workspace.id or len(copy.providers) != len(original.providers)
            or len(copy.actors) != len(original.actors) or len(copy.workflows) != len(original.workflows)):
        temporary.unlink()
        raise ValueError("The rewritten registry does not describe the same workspace")
    temporary.replace(target)
    return copy


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("--policy-port", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        write_local_registry(args.source, args.target, args.policy_port)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not write the local registry: {error}") from None
    print(f"Wrote {args.target} (Policy Sandbox site on port {args.policy_port})")


if __name__ == "__main__":
    sys.exit(main())
