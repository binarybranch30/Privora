"""Create a loopback-only development TLS certificate for local policy sources.

    python -m scripts.make_dev_cert certs/policy-site

Writes <prefix>.crt and <prefix>.key valid for https://127.0.0.1 only. Use it for the
local Policy Sandbox fallback; never reuse it for anything public.
"""
import argparse
import os
import shutil
import subprocess
from pathlib import Path


def find_openssl():
    """OpenSSL on PATH, or the copy that ships with Git for Windows."""
    found = shutil.which("openssl")
    if found:
        return found
    git = shutil.which("git")
    candidates = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git" / "usr" / "bin" / "openssl.exe"]
    if git:
        candidates += [Path(git).resolve().parent.parent / sub / "openssl.exe" for sub in ("usr/bin", "mingw64/bin")]
    return next((str(path) for path in candidates if path.is_file()), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("prefix")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    openssl = find_openssl()
    if not openssl:
        raise SystemExit("OpenSSL is required (it ships with Git for Windows)")
    prefix = Path(args.prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(args.days),
                    "-subj", "/CN=Privora local policy source", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", f"{prefix}.key", "-out", f"{prefix}.crt"], check=True, capture_output=True)
    print(f"Wrote {prefix}.crt and {prefix}.key (valid {args.days} days, 127.0.0.1 only)")


if __name__ == "__main__":
    main()
