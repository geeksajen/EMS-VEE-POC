"""Login, roles and audit identity over real HTTP.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

os.environ["EMS_DATABASE_URL"] = os.getenv("EMS_TEST_DATABASE_URL", "sqlite:///:memory:")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402
from sqlalchemy import select, text, update  # noqa: E402
from sqlalchemy.exc import DatabaseError  # noqa: E402

from app.auth import service  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuthSession, SecurityLog, TelemetryAuditLog, User, utcnow  # noqa: E402

PW = "correct horse 1"


class Client:
    def __init__(self, base: str):
        self.base, self.cookie, self.set_cookie = base, "", ""

    def __call__(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | list]:
        req = urllib.request.Request(
            self.base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "Cookie": self.cookie})
        try:
            with urllib.request.urlopen(req) as res:
                if res.headers.get("Set-Cookie"):
                    self.set_cookie = res.headers["Set-Cookie"]
                    self.cookie = self.set_cookie.split(";")[0]
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


class AuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(engine)
        with engine.begin() as conn:  # the server migrates at startup, from nothing
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        cls.pw_hash = service.hash_password(PW)  # deliberately slow, so only once
        cls.server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 20
        while not cls.server.started:
            if time.monotonic() > deadline or not cls.thread.is_alive():
                raise RuntimeError("server did not start")
            time.sleep(0.02)
        cls.base = f"http://127.0.0.1:{cls.server.servers[0].sockets[0].getsockname()[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(10)

    def setUp(self):
        service._failures.clear()
        with SessionLocal() as db:
            db.execute(text("DELETE FROM auth_sessions"))
            db.execute(text("DELETE FROM users"))
            db.commit()
            for role in service.Role:
                db.add(User(username=role.value, display_name=role.value, role=role.value,
                            password_hash=self.pw_hash, must_change_password=False, active=True))
            db.commit()

    def client(self, username: str | None = None, password: str = PW) -> Client:
        c = Client(self.base)
        if username:
            self.assertEqual(c("POST", "/api/auth/login", {"username": username, "password": password})[0], 200)
        return c

    def edit_body(self, c: Client) -> dict:
        ev = c("GET", "/api/exceptions?status=FAILED_UNRESOLVED&anomaly=OUT_OF_RANGE")[1][0]
        return {"meter_id": ev["meter_id"], "metric_type": ev["metric_type"], "start_time": ev["start_time"],
                "action": "MANUAL_OVERRIDE", "value": 1.0, "reason_code": "OTHER", "comment": "test edit"}

    def test_every_endpoint_needs_a_login(self):
        public = {("get", "/api/health"), ("post", "/api/auth/login"), ("post", "/api/auth/logout")}
        anon, checked = self.client(), 0
        for path, ops in app.openapi()["paths"].items():
            for method in ops:
                if (method, path) in public:
                    continue
                status, _ = anon(method.upper(), path.replace("{run_id}", "x").replace("{username}", "admin"),
                                 None if method in ("get", "delete") else {})
                self.assertEqual(status, 401, f"{method} {path}")
                checked += 1
        self.assertGreater(checked, 20)

    def test_roles(self):
        viewer, operator = self.client("viewer"), self.client("operator")
        for c in (viewer, operator):
            self.assertEqual(c("GET", "/api/kpi")[0], 200)
            self.assertEqual(c("GET", "/api/users")[0], 403)
            self.assertEqual(c("POST", "/api/admin/reset")[0], 403)
            self.assertEqual(c("DELETE", "/api/healthcheck/runs/x")[0], 403)
        for path in ("/api/vee/validate", "/api/vee/estimate", "/api/edits", "/api/healthcheck/runs",
                     "/api/healthcheck/runs/sample", "/api/healthcheck/runs/x/import"):
            self.assertEqual(viewer("POST", path, {})[0], 403, path)
            self.assertNotIn(operator("POST", path, {})[0], (401, 403), path)
        self.assertEqual(self.client("admin")("GET", "/api/users")[0], 200)

    def test_audit_actor_is_the_signed_in_user(self):
        admin = self.client("admin")
        self.assertEqual(admin("POST", "/api/admin/reset?force=true")[0], 200)
        c = self.client("operator")
        body = {**self.edit_body(c), "actor_id": "somebody-else"}
        self.assertEqual(c("POST", "/api/edits", body)[0], 200)
        with SessionLocal() as db:
            last = db.scalars(select(TelemetryAuditLog).order_by(TelemetryAuditLog.audit_id.desc())).first()
            self.assertEqual(last.actor_id, "operator")
            self.assertIn("DATA_RESET", set(db.scalars(select(SecurityLog.event))))

    def test_cookie_flags_and_logout(self):
        c = self.client("viewer")
        flags = c.set_cookie.lower()
        self.assertIn("httponly", flags)
        self.assertIn("samesite=strict", flags)
        old = c.cookie
        self.assertEqual(c("POST", "/api/auth/logout")[0], 200)
        c.cookie = old  # the old token must be dead on the server, not just forgotten by the browser
        self.assertEqual(c("GET", "/api/auth/me")[0], 401)

    def test_expired_session(self):
        c = self.client("viewer")
        with SessionLocal() as db:
            db.execute(update(AuthSession).values(expires_at=utcnow() - timedelta(seconds=1)))
            db.commit()
        self.assertEqual(c("GET", "/api/auth/me")[0], 401)

    def test_login_throttle(self):
        c = self.client()
        for _ in range(service.MAX_FAILURES):
            self.assertEqual(c("POST", "/api/auth/login", {"username": "viewer", "password": "nope"})[0], 401)
        status, body = c("POST", "/api/auth/login", {"username": "viewer", "password": PW})
        self.assertEqual(status, 401)
        self.assertIn("次數過多", body["detail"])
        self.client("operator")  # other accounts are not affected

    def test_new_account_must_change_password_first(self):
        admin = self.client("admin")
        new = {"username": "Alice", "display_name": "Alice", "role": "operator", "password": "temporary-1"}
        self.assertEqual(admin("POST", "/api/users", new)[1]["username"], "alice")
        self.assertEqual(admin("POST", "/api/users", new)[0], 422)  # taken
        self.assertEqual(admin("POST", "/api/users", {**new, "username": "system:x"})[0], 422)
        alice, other = self.client("alice", "temporary-1"), self.client("alice", "temporary-1")
        self.assertTrue(alice("GET", "/api/auth/me")[1]["must_change_password"])
        self.assertEqual(alice("GET", "/api/kpi")[0], 403)
        change = {"current_password": "temporary-1", "new_password": "temporary-1"}
        self.assertEqual(alice("POST", "/api/auth/password", change)[0], 422)
        change["new_password"] = "my own secret"
        self.assertEqual(alice("POST", "/api/auth/password", change)[0], 200)
        self.assertEqual(alice("GET", "/api/kpi")[0], 200)
        self.assertEqual(other("GET", "/api/auth/me")[0], 401)

    def test_deactivation_and_reset_end_sessions(self):
        admin = self.client("admin")
        op, viewer = self.client("operator"), self.client("viewer")
        self.assertEqual(admin("PATCH", "/api/users/operator", {"active": False})[0], 200)
        self.assertEqual(op("GET", "/api/kpi")[0], 401)
        self.assertEqual(op("POST", "/api/auth/login", {"username": "operator", "password": PW})[0], 401)
        self.assertEqual(admin("POST", "/api/users/viewer/password", {"password": "temporary-2"})[0], 200)
        self.assertEqual(viewer("GET", "/api/kpi")[0], 401)

    def test_last_admin_is_protected(self):
        admin = self.client("admin")
        self.assertEqual(admin("PATCH", "/api/users/admin", {"active": False})[0], 422)
        self.assertEqual(admin("PATCH", "/api/users/admin", {"role": "viewer"})[0], 422)
        admin("PATCH", "/api/users/operator", {"role": "admin"})
        self.assertEqual(admin("PATCH", "/api/users/admin", {"role": "viewer"})[0], 200)
        self.assertEqual(admin("GET", "/api/users")[0], 403)  # effective immediately

    def test_bootstrap_only_without_accounts(self):
        with SessionLocal() as db:
            self.assertIsNone(service.bootstrap_admin(db))
            db.execute(text("DELETE FROM users"))
            db.commit()
            password = service.bootstrap_admin(db)
        self.assertTrue(self.client("admin", password)("GET", "/api/auth/me")[1]["must_change_password"])

    def test_security_log_is_append_only_and_secrets_are_hashed(self):
        c = self.client("viewer")
        with SessionLocal() as db:
            self.assertNotIn(PW, db.get(User, "viewer").password_hash)
            self.assertNotIn(c.cookie.split("=")[1], set(db.scalars(select(AuthSession.token_hash))))
            with self.assertRaises(DatabaseError):
                db.execute(text("DELETE FROM security_log"))


if __name__ == "__main__":
    unittest.main()
