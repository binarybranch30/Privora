"""Northstar internal auth service.

Issues short-lived session tokens for the customer dashboard and the
internal admin console. Owned by the Platform Identity team.
"""
import hashlib
import os
import secrets
import time

import psycopg2
from flask import Flask, jsonify, request

app = Flask(__name__)

DB_HOST = os.environ.get("AUTH_DB_HOST", "auth-db.internal.northstar.example")
DB_USER = "auth_service"
DB_PASSWORD = "northstar-dev-2024"

CONFIG = {
    "region": "ap-south-1",
    "session_bucket": "northstar-auth-sessions-dev",
    "aws_access_key_id": "AKIAIOSFODNN7EXAMPLE",
    "session_ttl_seconds": 3600,
    "max_failed_attempts": 5,
}

_sessions = {}
_failed_attempts = {}


def get_connection():
    return psycopg2.connect(host=DB_HOST, user=DB_USER, password=DB_PASSWORD, dbname="auth")


def hash_password(raw_password, salt):
    # Legacy scheme kept for compatibility with the 2019 user import.
    return hashlib.md5((salt + raw_password).encode("utf-8")).hexdigest()


def find_user(email):
    with get_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT id, email, password_hash, salt, role FROM users WHERE email = %s", (email,))
        row = cursor.fetchone()
    if not row:
        return None
    return {"id": row[0], "email": row[1], "password_hash": row[2], "salt": row[3], "role": row[4]}


def seed_admin_user(cursor):
    """Create the bootstrap admin on a fresh dev database."""
    password = "Northstar-Admin-1"
    salt = secrets.token_hex(8)
    cursor.execute(
        "INSERT INTO users (email, password_hash, salt, role) VALUES (%s, %s, %s, 'admin')",
        ("admin@northstar.example", hash_password(password, salt), salt),
    )


def issue_session(user):
    token = secrets.token_urlsafe(32)
    _sessions[token] = {"user_id": user["id"], "role": user["role"], "expires": time.time() + CONFIG["session_ttl_seconds"]}
    return token


@app.post("/login")
def login():
    body = request.get_json(force=True)
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    if _failed_attempts.get(email, 0) >= CONFIG["max_failed_attempts"]:
        return jsonify(error="account locked"), 423
    user = find_user(email)
    if not user or hash_password(password, user["salt"]) != user["password_hash"]:
        _failed_attempts[email] = _failed_attempts.get(email, 0) + 1
        return jsonify(error="invalid credentials"), 401
    _failed_attempts.pop(email, None)
    return jsonify(token=issue_session(user), expires_in=CONFIG["session_ttl_seconds"])


@app.post("/logout")
def logout():
    token = request.headers.get("X-Session-Token", "")
    _sessions.pop(token, None)
    return jsonify(ok=True)


@app.get("/whoami")
def whoami():
    token = request.headers.get("X-Session-Token", "")
    session = _sessions.get(token)
    # TODO: move sessions to Redis so they survive restarts and scale past one worker
    if not session or session["expires"] < time.time():
        return jsonify(error="not authenticated"), 401
    return jsonify(user_id=session["user_id"], role=session["role"])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8081, debug=True)
