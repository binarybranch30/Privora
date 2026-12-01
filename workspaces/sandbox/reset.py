"""Reset the Sandbox between testers, in one command.

    python -m workspaces.sandbox.reset              # policy site, then Privora's Sandbox instance
    python -m workspaces.sandbox.reset --site-only  # just the Policy Sandbox site
    python -m workspaces.sandbox.reset --privora-only

1. The Policy Sandbox site publishes the original terms for every service that was edited (a new revision;
   history is kept) and, unless --keep-sessions, signs every tester out.
2. Privora's Sandbox instance cancels every held request with reason SANDBOX_RESET (tasks and their events
   stay in the audit) and re-reads every service's terms at once.

Secrets are read from the launcher's git-ignored files and never printed: the reset passcode from
secrets/policy-site.env (POLICY_SITE_RESET_PASSCODE, else POLICY_SITE_PASSCODE) and the admin secret from
.env.sandbox (LIVE_ADMIN_SECRET). The site address is POLICY_SITE_URL from secrets/policy-site.env when it is
set (the public site), otherwise the local https://127.0.0.1:8450 with the local certificate.
"""
import argparse
import sys
from contextlib import suppress
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
LOCAL_SITE = "https://127.0.0.1:8450"
LOCAL_PRIVORA = "http://127.0.0.1:8002"


class ResetError(RuntimeError):
    pass


def settings(path):
    return {key: value for key, value in dotenv_values(path, interpolate=False).items() if value} if path.exists() else {}


def reset_site(site, passcode, *, sign_out=True, verify=True, transport=None):
    if not passcode:
        raise ResetError("No reset passcode: set POLICY_SITE_RESET_PASSCODE or POLICY_SITE_PASSCODE in secrets/policy-site.env")
    with httpx.Client(base_url=site, verify=verify, timeout=30, trust_env=False, transport=transport) as http:
        response = http.post("/api/reset", params={"sign_out": "1"} if sign_out else None,
                             headers={"Authorization": f"Bearer {passcode}"})
    if response.status_code != 200:
        raise ResetError(f"The policy site refused the reset (HTTP {response.status_code}: {detail(response)})")
    return response.json()


def reset_privora(base, admin_secret, *, transport=None):
    if not admin_secret:
        raise ResetError("No admin secret: LIVE_ADMIN_SECRET is missing from .env.sandbox")
    with httpx.Client(base_url=base, timeout=60, trust_env=False, transport=transport) as http:
        headers = {"X-Privora-Live": "1"}
        login = http.post("/api/session", json={"secret": admin_secret}, headers=headers)
        if login.status_code != 200:
            raise ResetError(f"Privora refused the admin sign-in (HTTP {login.status_code})")
        # The session cookie is scoped to the dashboard's proxy path; send it directly to the instance.
        cookie = next((value for name, value in login.cookies.items() if name == "privora_session"), None)
        if not cookie:
            raise ResetError("Privora did not return a session")
        headers["Cookie"] = f"privora_session={cookie}"
        try:
            response = http.post("/api/sandbox/reset", headers=headers)
        finally:
            http.cookies.clear()
            with suppress(httpx.HTTPError):   # signing out is a courtesy; the session expires on its own
                http.request("DELETE", "/api/session", headers=headers)
    if response.status_code == 403:
        raise ResetError("Privora refused: reset works only on a Sandbox workspace")
    if response.status_code != 200:
        raise ResetError(f"Privora's reset failed (HTTP {response.status_code}: {detail(response)})")
    return response.json()


def detail(response):
    try:
        return str(response.json().get("detail", ""))[:200]
    except ValueError:
        return response.text[:200]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--site-only", action="store_true", help="reset only the Policy Sandbox site")
    group.add_argument("--privora-only", action="store_true", help="only cancel held work in Privora's Sandbox")
    parser.add_argument("--site", help="Policy Sandbox site address (default: POLICY_SITE_URL or the local site)")
    parser.add_argument("--privora", default=LOCAL_PRIVORA, help=f"Sandbox instance address (default {LOCAL_PRIVORA})")
    parser.add_argument("--keep-sessions", action="store_true", help="don't sign testers out of the policy site")
    args = parser.parse_args(argv)

    site_env = settings(ROOT / "secrets" / "policy-site.env")
    sandbox_env = settings(ROOT / ".env.sandbox")
    try:
        if not args.privora_only:
            site = (args.site or site_env.get("POLICY_SITE_URL") or LOCAL_SITE).rstrip("/")
            certificate = ROOT / "certs" / "policy-site.crt"
            verify = str(certificate) if site == LOCAL_SITE and certificate.exists() else True
            outcome = reset_site(site, site_env.get("POLICY_SITE_RESET_PASSCODE") or site_env.get("POLICY_SITE_PASSCODE"),
                                 sign_out=not args.keep_sessions, verify=verify)
            print(f"Policy site {site}: {outcome['changed']} service(s) back on their original terms, "
                  f"{outcome['signed_out']} tester session(s) ended.")
        if not args.site_only:
            outcome = reset_privora(args.privora.rstrip("/"), sandbox_env.get("LIVE_ADMIN_SECRET"))
            unread = sorted(name for name, status in outcome["refreshed"].items() if status != "OK")
            print(f"Privora Sandbox: {outcome['cancelled']} held request(s) cancelled (SANDBOX_RESET), "
                  f"{len(outcome['refreshed']) - len(unread)} service(s) re-read"
                  + (f"; couldn't read {', '.join(unread)}" if unread else "") + ".")
    except ResetError as error:
        print(f"Reset failed: {error}", file=sys.stderr)
        return 1
    except httpx.HTTPError as error:
        print(f"Reset failed: couldn't reach the server ({type(error).__name__})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
