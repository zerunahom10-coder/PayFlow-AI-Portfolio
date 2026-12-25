"""Local identity, server-side cookie sessions, workspace roles and invitations."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import uuid
import threading
from contextlib import contextmanager
from pathlib import Path
from . import core

DATA = Path(os.getenv("PAYFLOW_DATA", "data"))
SESSION_SECONDS = 12 * 3600
INVITE_SECONDS = 3600
COOKIE = "payflow_session"
USERNAME = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
# Built-in memory-hard scrypt; no password is ever stored in plaintext.
N, R, P = 2**15, 8, 1
_DUMMY_SALT = bytes.fromhex("38de9e3f0b4cc6ba997aa1c17dc645e0")
_HASH_SLOTS = threading.BoundedSemaphore(4)

class AuthError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def password_digest(password, salt):
    if not _HASH_SLOTS.acquire(blocking=False):
        raise AuthError(503,"Authentication is busy. Try again shortly.")
    try:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=N, r=R, p=P, dklen=32, maxmem=64*1024*1024)
    finally:
        _HASH_SLOTS.release()

def hash_password(password):
    salt = secrets.token_bytes(16)
    return "scrypt-v1$" + salt.hex() + "$" + password_digest(password, salt).hex()

def verify_password(password, stored):
    if not stored:
        password_digest(password, _DUMMY_SALT)
        return False
    try:
        version, salt, expected = stored.split("$")
        return version == "scrypt-v1" and hmac.compare_digest(password_digest(password, bytes.fromhex(salt)), bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False

def connect():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(DATA/"identity.sqlite3", isolation_level=None, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    return c

@contextmanager
def transaction():
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()

def init():
    c=connect()
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS users(
          id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
          workspace TEXT NOT NULL REFERENCES workspaces(id),
          role TEXT NOT NULL CHECK(role IN ('owner','reviewer')),
          password_hash TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS users_workspace ON users(workspace);
        CREATE TABLE IF NOT EXISTS sessions(
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
          csrf TEXT NOT NULL, expires REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
        CREATE TABLE IF NOT EXISTS invites(
          token_hash TEXT PRIMARY KEY, workspace TEXT NOT NULL REFERENCES workspaces(id),
          expires REAL NOT NULL, used_by TEXT REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS rate_limits(
          bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires REAL NOT NULL
        );
        """)
    finally: c.close()

def workspace_path(workspace):
    # Never accept a path or workspace identifier from an HTTP request body.
    if not re.fullmatch(r"[0-9a-f]{32}",workspace): raise RuntimeError("Invalid workspace ID")
    return DATA/"workspaces"/workspace/"ledger.sqlite3"

def workspaces():
    c=connect()
    try: return [r[0] for r in c.execute("SELECT id FROM workspaces ORDER BY id")]
    finally: c.close()

def throttle(bucket, limit, seconds):
    now=time.time()
    with transaction() as c:
        c.execute("DELETE FROM rate_limits WHERE expires<=?",(now,))
        row=c.execute("SELECT count FROM rate_limits WHERE bucket=?",(bucket,)).fetchone()
        if row and row["count"]>=limit:
            raise AuthError(429,"Too many attempts. Please wait and try again.")
        if row: c.execute("UPDATE rate_limits SET count=count+1 WHERE bucket=?",(bucket,))
        else: c.execute("INSERT INTO rate_limits VALUES(?,?,?)",(bucket,1,now+seconds))

def _public(row):
    return {k:row[k] for k in ("id","username","workspace","role")}

def register(username,password,invite=None):
    if not USERNAME.fullmatch(username): raise AuthError(400,"Use 3–32 letters, numbers, dots, hyphens or underscores.")
    if not 12<=len(password)<=128: raise AuthError(400,"Use a unique password with 12–128 characters.")
    username=username.lower()
    encoded=hash_password(password)
    now=time.time()
    uid=uuid.uuid4().hex
    with transaction() as c:
        if c.execute("SELECT 1 FROM users WHERE username=?",(username,)).fetchone():
            raise AuthError(409,"Username unavailable.")
        if invite:
            row=c.execute("SELECT * FROM invites WHERE token_hash=? AND used_by IS NULL AND expires>?",(digest(invite),now)).fetchone()
            if not row: raise AuthError(400,"Reviewer invitation is invalid or expired.")
            workspace=row["workspace"]
            role="reviewer"
            if c.execute("SELECT count(*) FROM users WHERE workspace=? AND enabled=1",(workspace,)).fetchone()[0]>=10:
                raise AuthError(409,"Workspace member limit reached.")
        else:
            if c.execute("SELECT count(*) FROM workspaces").fetchone()[0]>=int(os.getenv("PAYFLOW_MAX_WORKSPACES","200")):
                raise AuthError(503,"Portfolio sandbox capacity reached.")
            workspace=uuid.uuid4().hex
            role="owner"
            c.execute("INSERT INTO workspaces VALUES(?,?)",(workspace,now))
            with core.use_db(workspace_path(workspace)): core.init()
        c.execute("INSERT INTO users(id,username,workspace,role,password_hash,created) VALUES(?,?,?,?,?,?)",
                  (uid,username,workspace,role,encoded,now))
        if invite:
            c.execute("UPDATE invites SET used_by=? WHERE token_hash=?",(uid,digest(invite)))
        return _public(c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone())

def login(username,password):
    c=connect()
    try: row=c.execute("SELECT * FROM users WHERE username=?",(username.lower(),)).fetchone()
    finally: c.close()
    valid=verify_password(password,row["password_hash"] if row else None)
    if not row or not row["enabled"] or not valid: raise AuthError(401,"Invalid username or password.")
    return _public(row)

def create_session(user):
    raw=secrets.token_urlsafe(32)
    csrf=secrets.token_urlsafe(32)
    with transaction() as c:
        c.execute("DELETE FROM sessions WHERE expires<=?",(time.time(),))
        c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(digest(raw),user["id"],csrf,time.time()+SESSION_SECONDS))
    return raw, csrf

def session(raw):
    if not raw or len(raw)>128: return None
    c=connect()
    try:
        row=c.execute("""SELECT u.id,u.username,u.workspace,u.role,s.csrf FROM sessions s
                         JOIN users u ON s.user_id=u.id WHERE s.token_hash=? AND s.expires>? AND u.enabled=1""",(digest(raw),time.time())).fetchone()
        return dict(row) if row else None
    finally: c.close()

def logout(raw):
    if raw and len(raw)<=128:
        with transaction() as c: c.execute("DELETE FROM sessions WHERE token_hash=?",(digest(raw),))

def invite_reviewer(user):
    token=secrets.token_urlsafe(24)
    with transaction() as c:
        now=time.time()
        c.execute("DELETE FROM invites WHERE expires<=?",(now,))
        # One unused active invite each time; creating a new one revokes the earlier one.
        c.execute("DELETE FROM invites WHERE workspace=? AND used_by IS NULL",(user["workspace"],))
        c.execute("INSERT INTO invites(token_hash,workspace,expires) VALUES(?,?,?)",(digest(token),user["workspace"],now+INVITE_SECONDS))
    return token

def members(user):
    c=connect()
    try: return [dict(r) for r in c.execute("SELECT id,username,role,enabled FROM users WHERE workspace=? ORDER BY role,username",(user["workspace"],))]
    finally: c.close()

def revoke_reviewer(user,member):
    with transaction() as c:
        count=c.execute("UPDATE users SET enabled=0 WHERE id=? AND workspace=? AND role='reviewer' AND enabled=1",(member,user["workspace"])).rowcount
        if not count: raise AuthError(404,"Active reviewer not found.")
        c.execute("DELETE FROM sessions WHERE user_id=?",(member,))
