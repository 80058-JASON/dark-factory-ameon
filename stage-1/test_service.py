import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


PROBE_PLAN = {
    "steps": [
        {
            "method": "POST",
            "path": "/_test/reset/",
            "expected_status": 204,
            "body": {
                "teams": [{"team_id": "t1", "token": "team-token"}],
                "deployments": [
                    {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]}
                ],
                "feed_token": "feed-token",
                "scanner_token": "scanner-token",
                "ops_token": "ops-token",
            },
        },
        {
            "method": "POST",
            "path": "/releases",
            "token": "feed-token",
            "idempotency_key": "probe-r1",
            "expected_status": 201,
            "body": {"package": "libz", "version": "1.0.0", "day": 0},
        },
        {
            "method": "POST",
            "path": "/releases",
            "token": "feed-token",
            "idempotency_key": "probe-r2",
            "expected_status": 201,
            "body": {"package": "libz", "version": "1.2.0", "day": 0},
        },
        {
            "method": "POST",
            "path": "/advisories",
            "token": "feed-token",
            "idempotency_key": "probe-a1",
            "expected_status": 201,
            "body": {
                "advisory_id": "A1",
                "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                "severity": 75,
                "likelihood": 120,
                "day": 3,
            },
        },
        {
            "method": "POST",
            "path": "/deployments/d1/scans",
            "token": "scanner-token",
            "idempotency_key": "probe-s1",
            "expected_status": 200,
            "body": {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
        },
        {
            "method": "POST",
            "path": "/plans",
            "token": "ops-token",
            "idempotency_key": "probe-p1",
            "expected_status": 201,
            "body": {"day": 7, "slots": 1},
        },
    ]
}


class ServiceProcess:
    def __init__(self, workdir, port):
        self.workdir = workdir
        self.port = port
        self.proc = None

    def start(self):
        service_dir = os.path.dirname(os.path.abspath(__file__))
        service_path = os.path.join(service_dir, "service.py")
        env = os.environ.copy()
        env["PORT"] = str(self.port)
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (service_dir, env.get("PYTHONPATH")) if part
        )
        self.proc = subprocess.Popen(
            [sys.executable, service_path],
            cwd=self.workdir,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.wait_healthy()

    def wait_healthy(self):
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("service exited prematurely")
            try:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                if resp.status == 200:
                    conn.close()
                    return
                conn.close()
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError("service not healthy")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.mkdtemp(prefix="exposure-test-")
        cls.port = cls._free_port()
        cls.service = ServiceProcess(cls.tempdir, cls.port)
        cls.service.start()

    @classmethod
    def tearDownClass(cls):
        cls.service.stop()
        shutil.rmtree(cls.tempdir, ignore_errors=True)

    @staticmethod
    def _free_port():
        s = socket.socket()
        s.bind(("", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def setUp(self):
        self.reset_state()

    def reset_state(self, teams=None, deployments=None, feed_token=None, scanner_token=None, ops_token=None):
        body = {
            "teams": teams or [{"team_id": "t1", "token": "team-token"}],
            "deployments": deployments or [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]}],
            "feed_token": feed_token or "feed-token",
            "scanner_token": scanner_token or "scanner-token",
            "ops_token": ops_token or "ops-token",
        }
        status, _ = self.request("POST", "/_test/reset/", body=body)
        self.assertEqual(status, 204)

    def request(self, method, path, body=None, token=None, idempotency_key=None, expected_status=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        data = None
        if body is not None:
            data = json.dumps(body)
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        raw = resp.read()
        conn.close()
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        if expected_status is not None:
            self.assertEqual(status, expected_status, f"Expected {expected_status}, got {status}, body={raw}")
        return status, parsed

    def assert_error_code(self, status, body, code):
        self.assertIn("error", body)
        self.assertEqual(body["error"]["code"], code)

    # ---------------------------------------------------------------
    # Health and reset
    # ---------------------------------------------------------------
    def test_health(self):
        status, _ = self.request("GET", "/health")
        self.assertEqual(status, 200)

    def test_probe_plan(self):
        self.assertGreaterEqual(len(PROBE_PLAN["steps"]), 5)
        for step in PROBE_PLAN["steps"]:
            self.request(**step)

    def test_reset_initial_state(self):
        status, body = self.request("GET", "/deployments/d1", token="ops-token")
        self.assertEqual(status, 200)
        dep = body["deployment"]
        self.assertEqual(dep["deployment_id"], "d1")
        self.assertEqual(dep["packages"], [])
        self.assertIsNone(dep["last_scan_day"])

    # ---------------------------------------------------------------
    # Authentication and authorization
    # ---------------------------------------------------------------
    def test_missing_token_401(self):
        status, body = self.request("GET", "/deployments/d1")
        self.assertEqual(status, 401)
        self.assert_error_code(status, body, "unauthenticated")

    def test_unknown_token_401(self):
        status, body = self.request("GET", "/deployments/d1", token="bad-token")
        self.assertEqual(status, 401)
        self.assert_error_code(status, body, "unauthenticated")

    def test_forbidden_team_post_release(self):
        status, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="team-token",
            idempotency_key="k",
        )
        self.assertEqual(status, 403)
        self.assert_error_code(status, body, "forbidden")

    def test_unknown_deployment_404(self):
        status, body = self.request("GET", "/deployments/nope", token="ops-token")
        self.assertEqual(status, 404)
        self.assert_error_code(status, body, "not_found")

    # ---------------------------------------------------------------
    # Validation
    # ---------------------------------------------------------------
    def test_malformed_json_422(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(
            "POST", "/releases",
            body="{bad",
            headers={
                "Authorization": "Bearer feed-token",
                "Idempotency-Key": "k",
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        status = resp.status
        raw = resp.read()
        conn.close()
        self.assertEqual(status, 422)
        body = json.loads(raw)
        self.assert_error_code(status, body, "validation_failed")

    def test_missing_field_422(self):
        status, body = self.request(
            "POST", "/releases",
            body={"version": "1.0.0", "day": 0},
            token="feed-token",
            idempotency_key="k",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    def test_unknown_field_422(self):
        status, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0, "extra": 1},
            token="feed-token",
            idempotency_key="k",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    def test_invalid_version_422(self):
        status, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.2", "day": 0},
            token="feed-token",
            idempotency_key="k",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    def test_invalid_range_422(self):
        status, body = self.request(
            "POST", "/advisories",
            body={
                "advisory_id": "A1",
                "package": "libz",
                "ranges": [{"introduced": "2.0.0", "fixed": "1.0.0"}],
                "severity": 50,
                "likelihood": 100,
                "day": 0,
            },
            token="feed-token",
            idempotency_key="k",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    def test_missing_idempotency_key_422(self):
        status, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    # ---------------------------------------------------------------
    # Releases
    # ---------------------------------------------------------------
    def test_release_and_duplicate(self):
        body = {"package": "libz", "version": "1.0.0", "day": 0}
        status, resp = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key="k1")
        self.assertEqual(status, 201)
        self.assertEqual(resp["release"], body)

        status, resp = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key="k2")
        self.assertEqual(status, 409)
        self.assert_error_code(status, resp, "already_released")

    # ---------------------------------------------------------------
    # Advisories
    # ---------------------------------------------------------------
    def test_advisory_lifecycle(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key="r1",
        )
        status, body = self.request(
            "POST", "/advisories",
            body={
                "advisory_id": "A1",
                "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                "severity": 75,
                "likelihood": 120,
                "day": 3,
            },
            token="feed-token", idempotency_key="a1",
        )
        self.assertEqual(status, 201)
        adv = body["advisory"]
        self.assertEqual(adv["advisory_id"], "A1")
        self.assertEqual(adv["published_day"], 3)
        self.assertIsNone(adv["exploited_day"])

        status, body = self.request("GET", "/advisories/A1", token="ops-token")
        self.assertEqual(status, 200)
        self.assertEqual(body["advisory"]["advisory_id"], "A1")

        status, body = self.request(
            "POST", "/advisories/A1/exploited",
            body={"day": 9},
            token="feed-token", idempotency_key="e1",
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["advisory"]["exploited_day"], 9)

        status, body = self.request(
            "POST", "/advisories/A1/exploited",
            body={"day": 10},
            token="feed-token", idempotency_key="e2",
        )
        self.assertEqual(status, 409)
        self.assert_error_code(status, body, "already_exploited")

    # ---------------------------------------------------------------
    # Scans and deployments
    # ---------------------------------------------------------------
    def test_scan_and_get_deployment(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key="r1",
        )
        status, body = self.request(
            "POST", "/deployments/d1/scans",
            body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
            token="scanner-token", idempotency_key="s1",
        )
        self.assertEqual(status, 200)
        dep = body["deployment"]
        self.assertEqual(dep["packages"], [{"package": "libz", "version": "1.0.0"}])
        self.assertEqual(dep["last_scan_day"], 4)

        status, body = self.request("GET", "/deployments/d1", token="ops-token")
        self.assertEqual(status, 200)
        self.assertEqual(body["deployment"]["packages"], [{"package": "libz", "version": "1.0.0"}])

    def test_scan_unknown_release_409(self):
        status, body = self.request(
            "POST", "/deployments/d1/scans",
            body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
            token="scanner-token", idempotency_key="s1",
        )
        self.assertEqual(status, 409)
        self.assert_error_code(status, body, "unknown_release")

    def test_scan_duplicate_package_422(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key="r1",
        )
        status, body = self.request(
            "POST", "/deployments/d1/scans",
            body={
                "day": 4,
                "packages": [
                    {"package": "libz", "version": "1.0.0"},
                    {"package": "libz", "version": "1.0.0"},
                ],
            },
            token="scanner-token", idempotency_key="s1",
        )
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")

    def test_change_deployment(self):
        status, body = self.request(
            "POST", "/deployments/d1/changes",
            body={"day": 20, "criticality": 5, "windows": [1, 4]},
            token="ops-token", idempotency_key="c1",
        )
        self.assertEqual(status, 200)
        dep = body["deployment"]
        self.assertEqual(dep["criticality"], 5)
        self.assertEqual(dep["windows"], [1, 4])

        status, body = self.request("GET", "/deployments/d1", token="ops-token")
        self.assertEqual(body["deployment"]["criticality"], 5)

    # ---------------------------------------------------------------
    # Exposures
    # ---------------------------------------------------------------
    def _create_exposure(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key="r1",
        )
        self.request(
            "POST", "/advisories",
            body={
                "advisory_id": "A1",
                "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                "severity": 75,
                "likelihood": 120,
                "day": 3,
            },
            token="feed-token", idempotency_key="a1",
        )
        self.request(
            "POST", "/deployments/d1/scans",
            body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
            token="scanner-token", idempotency_key="s1",
        )

    def test_exposures(self):
        self._create_exposure()
        status, body = self.request("GET", "/exposures", token="ops-token")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["exposures"]), 1)
        exp = body["exposures"][0]
        self.assertEqual(exp["deployment_id"], "d1")
        self.assertEqual(exp["advisory_id"], "A1")
        self.assertEqual(exp["package"], "libz")
        self.assertEqual(exp["version"], "1.0.0")
        self.assertEqual(exp["opened_day"], 4)
        self.assertEqual(exp["fix_by"], 34)  # severity 75 -> +30
        self.assertFalse(exp["exploited"])
        self.assertFalse(exp["overdue"])

    def test_exposures_team_own_and_other_404(self):
        self.reset_state(
            teams=[
                {"team_id": "t1", "token": "team-token"},
                {"team_id": "t2", "token": "team2-token"},
            ],
            deployments=[
                {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0]},
                {"deployment_id": "d2", "team_id": "t2", "criticality": 3, "windows": [0]},
            ],
        )
        self._create_exposure()
        status, body = self.request("GET", "/exposures", token="team-token")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["exposures"]), 1)
        self.assertEqual(body["exposures"][0]["deployment_id"], "d1")

        status, body = self.request("GET", "/deployments/d2", token="team-token")
        self.assertEqual(status, 404)
        self.assert_error_code(status, body, "not_found")

    # ---------------------------------------------------------------
    # Plans
    # ---------------------------------------------------------------
    def test_plan(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key="r1",
        )
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.2.0", "day": 0},
            token="feed-token", idempotency_key="r2",
        )
        self.request(
            "POST", "/advisories",
            body={
                "advisory_id": "A1",
                "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                "severity": 75,
                "likelihood": 120,
                "day": 3,
            },
            token="feed-token", idempotency_key="a1",
        )
        self.request(
            "POST", "/deployments/d1/scans",
            body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
            token="scanner-token", idempotency_key="s1",
        )
        status, body = self.request(
            "POST", "/plans",
            body={"day": 7, "slots": 12},
            token="ops-token", idempotency_key="p1",
        )
        self.assertEqual(status, 201)
        plan = body["plan"]
        self.assertEqual(plan["day"], 7)
        self.assertEqual(plan["slots"], 12)
        self.assertEqual(len(plan["upgrades"]), 1)
        up = plan["upgrades"][0]
        self.assertEqual(up["deployment_id"], "d1")
        self.assertEqual(up["package"], "libz")
        self.assertEqual(up["version"], "1.2.0")

        status, body = self.request(
            "POST", "/plans",
            body={"day": 7, "slots": 12},
            token="ops-token", idempotency_key="p2",
        )
        self.assertEqual(status, 409)
        self.assert_error_code(status, body, "already_planned")

    # ---------------------------------------------------------------
    # Summary
    # ---------------------------------------------------------------
    def test_summary(self):
        self._create_exposure()
        status, body = self.request("GET", "/summary", token="ops-token")
        self.assertEqual(status, 200)
        self.assertEqual(body["day"], 4)  # highest accepted day from scan
        self.assertEqual(body["open_exposures"], 1)
        self.assertEqual(body["overdue"], 0)
        self.assertEqual(body["exploited_open"], 0)
        self.assertGreater(body["risk"], 0)

    # ---------------------------------------------------------------
    # Export / Import
    # ---------------------------------------------------------------
    def test_export_import(self):
        self._create_exposure()
        status, export_body = self.request("GET", "/_test/export")
        self.assertEqual(status, 200)

        self.reset_state()
        status, _ = self.request("POST", "/_test/import", body=export_body)
        self.assertEqual(status, 204)

        status, body = self.request("GET", "/deployments/d1", token="ops-token")
        self.assertEqual(status, 200)
        self.assertEqual(body["deployment"]["packages"], [{"package": "libz", "version": "1.0.0"}])

        status, body = self.request("GET", "/exposures", token="ops-token")
        self.assertEqual(len(body["exposures"]), 1)

    def test_import_invalid_422(self):
        status, body = self.request("POST", "/_test/import", body={"bad": "doc"})
        self.assertEqual(status, 422)
        self.assert_error_code(status, body, "validation_failed")
        # state unchanged
        status, body = self.request("GET", "/deployments/d1", token="ops-token")
        self.assertEqual(status, 200)

    # ---------------------------------------------------------------
    # Idempotency
    # ---------------------------------------------------------------
    def test_idempotency_release(self):
        key = "idem-1"
        body = {"package": "libz", "version": "1.0.0", "day": 0}
        status1, resp1 = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key=key)
        self.assertEqual(status1, 201)
        status2, resp2 = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key=key)
        self.assertEqual(status2, 201)
        self.assertEqual(resp1, resp2)

        status3, _ = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key="idem-2")
        self.assertEqual(status3, 409)

    def test_idempotency_different_body_same_key_409(self):
        key = "idem-3"
        status1, _ = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 0},
            token="feed-token", idempotency_key=key,
        )
        self.assertEqual(status1, 201)
        status2, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.1.0", "day": 0},
            token="feed-token", idempotency_key=key,
        )
        self.assertEqual(status2, 409)
        self.assert_error_code(status2, body, "idempotency_key_reuse")

    def test_idempotency_retry_before_stale(self):
        key = "idem-4"
        body = {"package": "libz", "version": "1.0.0", "day": 0}
        status1, resp1 = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key=key)
        self.assertEqual(status1, 201)

        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.1.0", "day": 5},
            token="feed-token", idempotency_key="idem-5",
        )
        status2, resp2 = self.request("POST", "/releases", body=body, token="feed-token", idempotency_key=key)
        self.assertEqual(status2, 201)
        self.assertEqual(resp1, resp2)

    # ---------------------------------------------------------------
    # Stale time
    # ---------------------------------------------------------------
    def test_stale_time(self):
        self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.0.0", "day": 5},
            token="feed-token", idempotency_key="k1",
        )
        status, body = self.request(
            "POST", "/releases",
            body={"package": "libz", "version": "1.1.0", "day": 3},
            token="feed-token", idempotency_key="k2",
        )
        self.assertEqual(status, 409)
        self.assert_error_code(status, body, "stale_time")

    # ---------------------------------------------------------------
    # Token rotation
    # ---------------------------------------------------------------
    def test_token_rotation(self):
        status, body = self.request(
            "POST", "/tokens",
            body={"team_id": "t1", "token": "new-team-token", "day": 12},
            token="ops-token", idempotency_key="t1",
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["token"], {"team_id": "t1", "day": 12})

        status, _ = self.request("GET", "/deployments/d1", token="team-token")
        self.assertEqual(status, 401)

        status, body = self.request("GET", "/deployments/d1", token="new-team-token")
        self.assertEqual(status, 200)

    # ---------------------------------------------------------------
    # Restart persistence
    # ---------------------------------------------------------------
    def test_restart_persistence(self):
        tempdir = tempfile.mkdtemp(prefix="exposure-restart-")
        port = self._free_port()
        service = ServiceProcess(tempdir, port)
        service.start()
        try:
            def req(method, path, body=None, token=None, idem=None):
                headers = {}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                if idem:
                    headers["Idempotency-Key"] = idem
                data = json.dumps(body) if body is not None else None
                if data is not None:
                    headers["Content-Type"] = "application/json"
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                status = resp.status
                raw = resp.read()
                conn.close()
                return status, json.loads(raw) if raw else None

            reset_body = {
                "teams": [{"team_id": "t1", "token": "team-token"}],
                "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0]}],
                "feed_token": "feed-token",
                "scanner_token": "scanner-token",
                "ops_token": "ops-token",
            }
            status, _ = req("POST", "/_test/reset", body=reset_body)
            assert status == 204

            status, _ = req(
                "POST", "/releases",
                body={"package": "libz", "version": "1.0.0", "day": 0},
                token="feed-token", idem="r1",
            )
            assert status == 201

            status, _ = req(
                "POST", "/deployments/d1/scans",
                body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
                token="scanner-token", idem="s1",
            )
            assert status == 200

            service.stop()
            service = ServiceProcess(tempdir, port)
            service.start()

            status, body = req("GET", "/deployments/d1", token="ops-token")
            assert status == 200
            assert body["deployment"]["packages"] == [{"package": "libz", "version": "1.0.0"}]
            assert body["deployment"]["last_scan_day"] == 4
        finally:
            service.stop()
            shutil.rmtree(tempdir, ignore_errors=True)


if __name__ == "__main__":
    if "--probe-plan" in sys.argv:
        print(json.dumps(PROBE_PLAN))
    else:
        unittest.main()
