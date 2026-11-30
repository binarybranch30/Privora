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
    prefix = Path(args.prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    try:
        with_cryptography(prefix, args.days)
    except ImportError:
        # macOS ships LibreSSL, whose openssl may lack -addext; the cryptography package avoids that.
        openssl = find_openssl()
        if not openssl:
            raise SystemExit("OpenSSL or the Python cryptography package is required") from None
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(args.days),
                        "-subj", "/CN=Privora local policy source", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", f"{prefix}.key", "-out", f"{prefix}.crt"], check=True, capture_output=True)
    print(f"Wrote {prefix}.crt and {prefix}.key (valid {args.days} days, 127.0.0.1 only)")


def with_cryptography(prefix, days):
    import datetime
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Privora local policy source")])
    start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(start)
                   .not_valid_after(start + datetime.timedelta(days=days))
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                   .sign(key, hashes.SHA256()))
    Path(f"{prefix}.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                       serialization.NoEncryption()))
    Path(f"{prefix}.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    main()
