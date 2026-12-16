import unittest
import json
import urllib.request
import urllib.error
import threading
import time
import os
import sys
import socket

sys.path.insert(0, os.path.dirname(__file__))
import server

def get_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

class TestExposureService(unittest.TestCase):
    port = None
    server_thread = None

    @classmethod
    def setUpClass(cls):
        cls.port = get_free_port()
        os.environ["PORT"] = str(cls.port)
        state_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"test_state_{cls.port}.json")
        os.environ["STATE_FILE"] = state_file
        server.STATE_FILE = state_file
        if os.path.exists(state_file):
            os.remove(state_file)
        server.store.reset_state()
        
        cls.server_thread = threading.Thread(target=server.run, daemon=True)
        cls.server_thread.start()
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        state_file = os.environ.get("STATE_FILE")
        if state_file and os.path.exists(state_file):
            os.remove(state_file)

    def make_request(self, method, path, data=None, headers=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        req_headers = headers or {}
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
        
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                resp_body = resp.read().decode("utf-8")
                return resp.status, json.loads(resp_body) if resp_body else {}
        except urllib.error.HTTPError as e:
            resp_body = e.read().decode("utf-8")
            return e.code, json.loads(resp_body) if resp_body else {}

    def test_01_health(self):
        status, body = self.make_request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body.get("status"), "ok")

    def test_02_release_creation_and_duplication(self):
        headers = {"Idempotency-Key": "key1"}
        status, body = self.make_request("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 1}, headers)
        self.assertEqual(status, 201)
        self.assertEqual(body["release"]["package"], "libz")

        # Retry with same idempotency key -> returns original 201 response
        status2, body2 = self.make_request("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 1}, headers)
        self.assertEqual(status2, 201)
        self.assertEqual(body2, body)

    def test_03_advisories_and_exploited(self):
        headers = {"Idempotency-Key": "adv1"}
        status, body = self.make_request("POST", "/advisories", {
            "advisory_id": "GHSA-1",
            "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.0.1"}],
            "severity": 80,
            "likelihood": 500,
            "day": 1
        }, headers)
        self.assertEqual(status, 201)

        headers_exp = {"Idempotency-Key": "exp1"}
        status, body = self.make_request("POST", "/advisories/GHSA-1/exploited", {"day": 2}, headers_exp)
        self.assertEqual(status, 200)
        self.assertEqual(body["advisory"]["exploited_day"], 2)

if __name__ == "__main__":
    unittest.main()
