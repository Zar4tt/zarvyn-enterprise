from http.server import ThreadingHTTPServer
import http.client
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import service as s


class Enterprise(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        s.setup(self.path)
        self.key = s.KEYS["amber"]

    def test_scope_and_replay(self) -> None:
        self.assertEqual(s.submit(self.path, "jade", self.key, "one", "ok"), 403)
        self.assertEqual(s.submit(self.path, "amber", self.key, "!", "ok"), 400)
        self.assertEqual(s.submit(self.path, "amber", self.key, "one", "ok"), 202)
        self.assertEqual(s.submit(self.path, "amber", self.key, "one", "ok"), 200)
        self.assertEqual(s.submit(self.path, "amber", self.key, "one", "denied"), 409)
        self.assertEqual(
            s.submit(self.path, "jade", s.KEYS["jade"], "one", "denied"), 202
        )
        self.assertEqual(s.worker(self.path), 2)
        self.assertEqual(s.worker(self.path), 0)
        self.assertEqual(s.metrics(self.path)["alerts"], 1)

    def test_concurrent_duplicates(self) -> None:
        def deliver(_: int) -> int:
            return s.submit(self.path, "amber", self.key, "race", "denied")

        with ThreadPoolExecutor(6) as pool:
            result = list(pool.map(deliver, range(20)))
        self.assertEqual(sorted(result), [200] * 19 + [202])
        self.assertEqual(s.metrics(self.path)["events"], 1)

    def test_restore(self) -> None:
        s.submit(self.path, "amber", self.key, "b", "denied")
        dst = self.path.with_name("copy.db")
        self.assertEqual(len(s.snapshot(self.path, dst)), 64)
        self.assertEqual(s.worker(dst), 1)
        self.assertEqual(s.metrics(dst)["alerts"], 1)
        self.assertEqual(s.metrics(self.path)["pending"], 1)
        with self.assertRaises(ValueError):
            s.snapshot(self.path, dst)

    def test_http(self) -> None:
        previous = s.DATA
        s.DATA = self.path
        self.addCleanup(setattr, s, "DATA", previous)
        with ThreadingHTTPServer(("127.0.0.1", 0), s.Handler) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                for tenant, expected in [("amber", 202), ("jade", 403)]:
                    conn = http.client.HTTPConnection(
                        "127.0.0.1", srv.server_port, timeout=4
                    )
                    conn.request(
                        "POST",
                        "/events/" + tenant,
                        json.dumps({"id": "a", "event": "ok"}),
                        {"Authorization": "Bearer " + self.key},
                    )
                    res = conn.getresponse()
                    self.assertEqual(res.status, expected)
                    self.assertIn("trace", json.loads(res.read()))
                    conn.close()
                self.assertEqual(s.metrics(self.path)["blocked"], 1)
            finally:
                srv.shutdown()
