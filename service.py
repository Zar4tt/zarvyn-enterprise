"""Local training service, one SQLite connection per request."""

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator
from uuid import uuid4

ROOT = Path(__file__).parent
DATA = Path.cwd() / "state" / "events.db"
KEYS = {tenant: secrets.token_urlsafe() for tenant in ("amber", "jade")}


@contextmanager
def session(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5)
    try:
        with con:
            yield con
    finally:
        con.close()


def setup(path: Path) -> None:
    with session(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            tenant TEXT, uid TEXT, kind TEXT, done INTEGER DEFAULT 0,
            PRIMARY KEY(tenant,uid));
        CREATE TABLE IF NOT EXISTS alerts (
            tenant TEXT, uid TEXT, rule TEXT, PRIMARY KEY(tenant,uid));
        CREATE TABLE IF NOT EXISTS audit (
            ts INTEGER, trace TEXT, tenant TEXT, status INTEGER, elapsed_us INTEGER);
        """)


def submit(path: Path, tenant: str, key: str, uid: str, kind: str) -> int:
    if tenant not in KEYS or not hmac.compare_digest(KEYS[tenant], key):
        return 403
    if (
        kind not in ("denied", "ok")
        or not uid.isascii()
        or not uid.isalnum()
        or len(uid) > 64
    ):
        return 400
    with session(path) as db:
        result = db.execute(
            "INSERT OR IGNORE INTO jobs(tenant,uid,kind) VALUES (?,?,?)",
            (tenant, uid, kind),
        )
        if result.rowcount == 1:
            return 202
        old = db.execute(
            "SELECT kind FROM jobs WHERE tenant=? AND uid=?", (tenant, uid)
        ).fetchone()
        return 200 if old[0] == kind else 409


def worker(path: Path) -> int:
    with session(path) as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(
            "SELECT tenant,uid,kind FROM jobs WHERE done=0 LIMIT 100"
        ).fetchall()
        for tenant, uid, kind in rows:
            if kind == "denied":
                db.execute(
                    "INSERT INTO alerts VALUES (?,?,?)", (tenant, uid, "access-denied")
                )
            db.execute("UPDATE jobs SET done=1 WHERE tenant=? AND uid=?", (tenant, uid))
        return len(rows)


def metrics(path: Path) -> dict[str, int]:
    with session(path) as db:
        return {
            "events": db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            "alerts": db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0],
            "pending": db.execute("SELECT COUNT(*) FROM jobs WHERE done=0").fetchone()[
                0
            ],
            "blocked": db.execute(
                "SELECT COUNT(*) FROM audit WHERE status=403"
            ).fetchone()[0],
        }


def snapshot(source: Path, target: Path) -> str:
    if not source.is_file() or target.exists():
        raise ValueError("Require an existing source and a fresh destination")
    with session(source) as src, session(target) as dest:
        src.backup(dest)
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Invalid snapshot")
    return hashlib.sha256(target.read_bytes()).hexdigest()


def record(path: Path, tenant: str, code: int, started: int) -> str:
    trace = uuid4().hex
    elapsed = (time.monotonic_ns() - started) // 1000
    with session(path) as db:
        db.execute(
            "INSERT INTO audit VALUES (?,?,?,?,?)",
            (int(time.time()), trace, tenant, code, elapsed),
        )
    print(
        json.dumps(
            dict(
                app="enterprise",
                trace=trace,
                tenant=tenant,
                status=code,
                event="denied" if code == 403 else "request",
                elapsed_us=elapsed,
            )
        ),
        flush=True,
    )
    return trace


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def reply(self, code: int, body: bytes, mime: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/":
            self.reply(
                200, (ROOT / "zarvyn_ui" / "index.html").read_bytes(), "text/html; charset=utf-8"
            )
        elif self.path == "/metrics":
            self.reply(200, json.dumps(metrics(DATA)).encode())
        elif self.path == "/health":
            self.reply(200, b'{"status":"ok"}')
        else:
            self.reply(404, b"{}")

    def do_POST(self) -> None:
        started = time.monotonic_ns()
        tenant = (
            self.path.removeprefix("/events/")
            if self.path.startswith("/events/")
            else ""
        )
        code = 400
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if 1 <= size <= 2048:
                data = json.loads(self.rfile.read(size))
                key = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if (
                    isinstance(data, dict)
                    and isinstance(data.get("id"), str)
                    and isinstance(data.get("event"), str)
                    and key.isascii()
                    and self.headers.get("Authorization", "").startswith("Bearer ")
                ):
                    code = submit(DATA, tenant, key, data["id"], data["event"])
        except ValueError:
            pass
        trace = record(DATA, tenant if tenant in KEYS else "unknown", code, started)
        self.reply(code, json.dumps({"trace": trace}).encode())


def demo() -> None:
    import threading

    setup(DATA)
    with session(DATA) as db:
        if not db.execute("SELECT 1 FROM jobs").fetchone():
            for i in range(12):
                submit(
                    DATA,
                    "amber",
                    KEYS["amber"],
                    f"sample{i}",
                    "denied" if i % 4 == 0 else "ok",
                )
            record(
                DATA,
                "jade",
                submit(DATA, "jade", KEYS["amber"], "sample", "ok"),
                time.monotonic_ns(),
            )
    worker(DATA)
    stop = threading.Event()

    def drain() -> None:
        while not stop.wait(0.5):
            worker(DATA)

    with ThreadingHTTPServer(("127.0.0.1", 8181), Handler) as server:
        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        print("ZARVYN Enterprise  http://127.0.0.1:8181", metrics(DATA), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            thread.join()


if __name__ == "__main__":
    demo()
