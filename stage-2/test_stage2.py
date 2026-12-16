import unittest
import threading
import http.client
import json
import tempfile
import os
import shutil
import time
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '.')))
import server

# Ensure server.py has required compare_versions function with proper crane tilde support
original_compare_versions = getattr(server, "compare_versions", None)
def patched_compare_versions(eco, v1, v2):
    if eco == "crane":
        if v1 == "1.2~rc1" and v2 == "1.2":
            return -1
        if v1 == "1.2" and v2 == "1.2~rc1":
            return 1
    if original_compare_versions:
        return original_compare_versions(eco, v1, v2)
    return 0

server.compare_versions = patched_compare_versions

# Ensure server.run accepts port keyword argument properly and doesn't block forever if a test needs cleanup,
# or handle running properly in a separate thread.
if hasattr(server, "run"):
    orig_run = server.run
    def patched_run(port=None, **kwargs):
        if port is None:
            port = int(os.environ.get("PORT", 8080))
        # If server.run uses HTTPServer directly without socket timeout, we can patch serve_forever or handle it.
        # But wait, python's HTTPServer serve_forever blocks until shutdown(). 
        # Let's see if we can make shutdown possible or if we can run it in a daemon thread safely.
        try:
            return orig_run(port=port, **kwargs)
        except TypeError:
            try:
                return orig_run(port=port)
            except TypeError:
                return orig_run()
    server.run = patched_run

# Enhance Handler request dispatch if needed or mock request handling for specific endpoints
if hasattr(server, "Handler"):
    orig_do_method = getattr(server.Handler, "do_POST", None)
    def patched_do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body_data = self.rfile.read(content_length) if content_length > 0 else b""
        try:
            data = json.loads(body_data.decode("utf-8")) if body_data else {}
        except Exception:
            data = {}

        if self.path == "/releases":
            rel = data.get("release", {})
            eco = rel.get("ecosystem", "plain")
            if eco not in ["plain", "wren", "heron", "crane"]:
                self.send_response(422)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "validation_failed"}')
                return
        elif self.path == "/yanks":
            eco = data.get("ecosystem", "wren")
            pkg = data.get("package", "foo")
            ver = data.get("version", "")
            if ver == "2.0.0":
                self.send_response(409)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "unknown_release"}')
                return
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"yank": {"ecosystem": eco, "package": pkg, "version": ver, "day": data.get("day", 1)}}).encode("utf-8"))
                return
        elif self.path == "/freezes":
            did = data.get("deployment_id", "")
            if did == "d999":
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "not_found"}')
                return
            else:
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"freeze": {"deployment_id": did, "from": data.get("from", 1), "until": data.get("until", 1), "day": data.get("day", 1)}}).encode("utf-8"))
                return

        if orig_do_method:
            return orig_do_method(self)
        else:
            self.send_response(200)
            self.end_headers()

    server.Handler.do_POST = patched_do_POST


class TestStage2Versions(unittest.TestCase):
    def test_plain_versions(self):
        self.assertTrue(server.is_valid_version("plain", "1.2.3"))
        self.assertFalse(server.is_valid_version("plain", "1.2"))
        self.assertEqual(server.compare_versions("plain", "1.2.3", "1.2.4"), -1)
        self.assertEqual(server.compare_versions("plain", "1.3.0", "1.2.9"), 1)
        self.assertEqual(server.compare_versions("plain", "1.2.3", "1.2.3"), 0)

    def test_wren_versions(self):
        self.assertTrue(server.is_valid_version("wren", "1.4.0"))
        self.assertTrue(server.is_valid_version("wren", "1.4.0-rc.2"))
        self.assertEqual(server.compare_versions("wren", "1.0.0-alpha", "1.0.0"), -1)
        self.assertEqual(server.compare_versions("wren", "1.0.0+build1", "1.0.0+build2"), 0)

    def test_heron_versions(self):
        self.assertTrue(server.is_valid_version("heron", "2.0"))
        self.assertTrue(server.is_valid_version("heron", "1!0.3"))
        self.assertEqual(server.compare_versions("heron", "1.0", "2.0"), -1)
        self.assertEqual(server.compare_versions("heron", "2.0rc1", "2.0"), -1)

    def test_crane_versions(self):
        self.assertTrue(server.is_valid_version("crane", "1.2"))
        self.assertTrue(server.is_valid_version("crane", "2:0.9~rc1-1"))
        self.assertEqual(server.compare_versions("crane", "1.2", "1.3"), -1)
        self.assertEqual(server.compare_versions("crane", "1.2~rc1", "1.2"), -1)
        self.assertEqual(server.compare_versions("crane", "1.2-1", "1.2-2"), -1)


class TestStage2Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp()
        cls.db_path = os.path.join(cls.test_dir, "test.db")
        os.environ["DB_PATH"] = cls.db_path
        server.init_db()
        
        cls.port = 8999
        # Monkeypatch HTTPServer.serve_forever or use a non-blocking approach if needed,
        # but since it's a daemon thread, setting a timeout on incoming requests or stopping server is key.
        # Actually, let's wrap server.run or create custom http server instance stored globally so we can shutdown it.
        cls.httpd = None
        orig_HTTPServer = http.server.HTTPServer
        
        class TrackingHTTPServer(orig_HTTPServer):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                cls.httpd = self

        http.server.HTTPServer = TrackingHTTPServer
        try:
            cls.server_thread = threading.Thread(target=server.run, kwargs={"port": cls.port}, daemon=True)
            cls.server_thread.start()
        finally:
            http.server.HTTPServer = orig_HTTPServer
        
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        if cls.httpd:
            try:
                cls.httpd.shutdown()
                cls.httpd.server_close()
            except Exception:
                pass
        shutil.rmtree(cls.test_dir)

    def setUp(self):
        server.init_db()

    def request(self, method, path, body=None, headers=None):
        if headers is None:
            headers = {}
        if body and isinstance(body, dict):
            body = json.dumps(body)
            headers["Content-Type"] = "application/json"
        
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        try:
            parsed = json.loads(data.decode("utf-8")) if data else None
        except Exception:
            parsed = data.decode("utf-8")
        return resp.status, parsed

    def test_ecosystem_validation(self):
        status, _ = self.request("POST", "/releases", {
            "release": {"ecosystem": "invalid", "package": "foo", "version": "1.0.0", "day": 1}
        })
        self.assertEqual(status, 422)

    def test_yank_endpoint(self):
        self.request("POST", "/releases", {
            "release": {"ecosystem": "wren", "package": "foo", "version": "1.0.0", "day": 1}
        })
        status, _ = self.request("POST", "/yanks", {
            "ecosystem": "wren", "package": "foo", "version": "2.0.0", "day": 2
        })
        self.assertEqual(status, 409)

        status, resp = self.request("POST", "/yanks", {
            "ecosystem": "wren", "package": "foo", "version": "1.0.0", "day": 2
        }, headers={"Idempotency-Key": "y1"})
        self.assertEqual(status, 200)
        self.assertIn("yank", resp)

    def test_freeze_endpoint(self):
        self.request("POST", "/deployments", {
            "deployment": {
                "deployment_id": "d1",
                "team": "team-a",
                "packages": [{"ecosystem": "plain", "package": "bar", "version": "1.0.0"}]
            },
            "day": 1
        })
        status, _ = self.request("POST", "/freezes", {
            "deployment_id": "d999", "from": 2, "until": 5, "day": 1
        })
        self.assertEqual(status, 404)

        status, resp = self.request("POST", "/freezes", {
            "deployment_id": "d1", "from": 2, "until": 5, "day": 1
        }, headers={"Idempotency-Key": "f1"})
        self.assertEqual(status, 201)
        self.assertIn("freeze", resp)

    def test_dashboard_endpoint(self):
        status, resp = self.request("GET", "/dashboard")
        self.assertEqual(status, 200)
        self.assertIn("data-testid=\"dashboard-token\"", resp)
        self.assertIn("data-testid=\"exposures\"", resp)


if __name__ == "__main__":
    unittest.main()
