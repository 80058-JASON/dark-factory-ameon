import unittest
import urllib.request
import urllib.error
import json
import os
import tempfile
import threading
import time
import socket
import server

def get_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('localhost', 0))
        return s.getsockname()[1]

class TestExposureApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_file = tempfile.NamedTemporaryFile(delete=False)
        cls.db_file.close()
        os.environ["DB_PATH"] = cls.db_file.name
        port = get_free_port()
        os.environ["PORT"] = str(port)
        server.init_db()
        cls.server_thread = threading.Thread(target=lambda: server.run(port), daemon=True)
        cls.server_thread.start()
        time.sleep(0.5)
        cls.base_url = f"http://localhost:{port}"

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.db_file.name):
            os.unlink(cls.db_file.name)

    def _request(self, method, path, headers=None, data=None):
        url = self.base_url + path
        req_headers = {}
        if headers:
            req_headers.update(headers)
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                content = resp.read()
                try:
                    data = json.loads(content.decode("utf-8")) if content else {}
                except Exception:
                    data = content.decode("utf-8")
                return resp.status, data, dict(resp.headers)
        except urllib.error.HTTPError as e:
            content = e.read()
            try:
                err_body = json.loads(content.decode("utf-8")) if content else {}
            except Exception:
                err_body = content.decode("utf-8")
            return e.code, err_body, dict(e.headers)

    def test_health(self):
        status, body, _ = self._request("GET", "/health")
        self.assertEqual(status, 200)

    def test_reset_and_tokens(self):
        reset_payload = {
            "teams": [{"team_id": "t1", "token": "token-t1"}],
            "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]}],
            "feed_token": "token-feed",
            "scanner_token": "token-scanner",
            "ops_token": "token-ops"
        }
        status, _, _ = self._request("POST", "/_test/reset", data=reset_payload)
        self.assertEqual(status, 204)

        status, body, _ = self._request("POST", "/tokens", 
                                        headers={"Authorization": "Bearer token-ops", "Idempotency-Key": "k1"},
                                        data={"team_id": "t1", "role": "team", "token": "token-t1-new", "day": 0})
        self.assertEqual(status, 200)

if __name__ == "__main__":
    unittest.main()
