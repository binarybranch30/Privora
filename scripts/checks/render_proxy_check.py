# Usage: .venv/bin/python scripts/checks/render_proxy_check.py "$PWD"
"""Run the policy site exactly as render.yaml starts it, behind an emulated Render proxy hop, and check the
login lockout is per visitor, the reset counter is separate, spoofed X-Forwarded-For entries don't help an
attacker, and the editor cookie is Secure."""
import os, re, signal, subprocess, sys, tempfile, time
import httpx

root = sys.argv[1]
text = open(os.path.join(root, "render.yaml")).read()
start = re.search(r"^\s*startCommand:\s*(.+)$", text, re.M).group(1).strip()
pairs = re.findall(r"-\s*key:\s*(\S+)\s*\n\s*value:\s*\"?([^\"\n]*)\"?", text)
service = {"startCommand": start, "envVars": [{"key": k, "value": v} for k, v in pairs]}
port = "3171"
env = {**os.environ, "PORT": port, "POLICY_SITE_PASSCODE": "judge-passcode-123", "POLICY_SITE_RESET_PASSCODE": "reset-passcode-456"}
for item in service["envVars"]:
    if "value" in item:
        env[item["key"]] = str(item["value"])
env["POLICY_SITE_DB"] = os.path.join(tempfile.mkdtemp(), "policy-site.db")       # not the real /tmp path
command = service["startCommand"].replace("$PORT", port).replace("0.0.0.0", "127.0.0.1")
print("start command (from render.yaml):", command, "| BEHIND_PROXY =", env.get("POLICY_SITE_BEHIND_PROXY"))
proc = subprocess.Popen([os.path.join(root, ".venv/bin/python"), "-m"] + command.split(), cwd=root, env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
base = f"http://127.0.0.1:{port}"
try:
    for _ in range(60):
        try:
            if httpx.get(base + "/robots.txt").status_code == 200: break
        except httpx.HTTPError: pass
        time.sleep(0.5)

    def via_render(visitor, spoof=None):
        # Render appends the connecting client's address; anything the visitor sent stays on the left.
        return {"X-Forwarded-For": (f"{spoof}, " if spoof else "") + visitor, "X-Forwarded-Proto": "https"}

    def login(visitor, passcode, spoof=None):
        return httpx.post(base + "/login", data={"passcode": passcode, "next": "/"}, headers=via_render(visitor, spoof))

    results = {}
    # 1. An attacker guesses wrong until locked out, also spoofing the judge's address on the left.
    codes = [login("203.0.113.9", "wrong", spoof="198.51.100.7").status_code for _ in range(12)]
    results["attacker locked out"] = codes[-1] == 429
    # 2. The judge, from their own address, still signs in, and gets a Secure cookie.
    judge = login("198.51.100.7", "judge-passcode-123")
    cookie = judge.headers.get("set-cookie", "")
    results["judge still signs in"] = judge.status_code in (302, 303)
    results["editor cookie is Secure"] = "secure" in cookie.lower()
    # 3. The attacker's lockout didn't touch the reset counter for anyone.
    reset = httpx.post(base + "/api/reset", headers={**via_render("198.51.100.7"), "Authorization": "Bearer reset-passcode-456"})
    results["reset still works"] = reset.status_code == 200
    # 4. Spoofing a different left-most address doesn't reset the attacker's own count.
    results["spoofing doesn't unlock attacker"] = login("203.0.113.9", "wrong", spoof="192.0.2.55").status_code == 429
    for name, ok in results.items():
        print(("PASS " if ok else "FAIL ") + name)
    sys.exit(0 if all(results.values()) else 1)
finally:
    os.killpg(proc.pid, signal.SIGTERM)
